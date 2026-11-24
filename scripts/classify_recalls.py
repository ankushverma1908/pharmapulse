"""Classify recall reasons + extract the active ingredient with Gemini.

Step 1 (free, no API call):  python scripts/classify_recalls.py --input data/work/sample_50.csv --estimate-only
Step 2 (spends money/quota): python scripts/classify_recalls.py --input data/work/sample_50.csv --model gemini-3.1-flash-lite --prompt v1 --yes
Safety: nothing is sent unless you pass --yes; the run stops if list-price cost passes --max-cost-usd.
Works in rounds: failed records are retried after a cooldown, so an overloaded API (HTTP 503) does not need babysitting.
"""
import _bootstrap  # noqa: F401
import argparse
import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from pharmapulse import config
from pharmapulse.gemini import GeminiClient, GeminiError, GeminiQuotaError, list_cost, load_pricing
from pharmapulse.llm_schema import build_system, build_user, parse_response

FULL_RUN_RECORDS = 18166   # recalls in the database (from your run)


def tok(text: str) -> int:
    return max(1, len(text) // 4)       # rough rule of thumb: ~4 characters per token


def estimate(rows, system, pricing, models, assume_out, assume_think):
    in_tokens = sum(tok(system) + tok(build_user(r["product_description"], r["reason_for_recall"])) + 10 for r in rows)
    out_tokens = (assume_out + assume_think) * len(rows)
    print(f"\nESTIMATE for {len(rows)} records (rough: ~4 chars/token; output assumed {assume_out} tokens "
          f"+ {assume_think} thinking tokens per record)")
    print(f"{'model':26} {'input tok':>10} {'output tok':>11} {'list cost $':>12} {'per 1,000 $':>12} {'full run $':>11}")
    for m in models:
        c = list_cost(pricing, m, in_tokens, out_tokens)
        print(f"{m:26} {in_tokens:>10} {out_tokens:>11} {c:>12.4f} {1000 * c / len(rows):>12.3f} "
              f"{FULL_RUN_RECORDS * c / len(rows):>11.2f}")
    print("List cost = paid-tier Standard price. Free tier would be $0 but content may be used to improve "
          "Google products. Verify prices in config/llm_pricing.json against Google AI Studio.\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--model", default="gemini-3.1-flash-lite")
    ap.add_argument("--prompt", default="v1", choices=["v1", "v2"])
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--estimate-only", action="store_true")
    ap.add_argument("--yes", action="store_true", help="confirm that you want to call the API")
    ap.add_argument("--max-cost-usd", type=float, default=0.50, help="hard stop on list-price cost")
    ap.add_argument("--assume-out", type=int, default=60)
    ap.add_argument("--assume-think", type=int, default=0, help="assumed thinking tokens per record (estimate only)")
    ap.add_argument("--thinking-level", default=None, help="optional, passed to the API if set (e.g. low)")
    ap.add_argument("--out-dir", default="data/work")
    ap.add_argument("--min-interval", type=float, default=5.0,
                    help="seconds between API calls (5 keeps you under a 15-requests-per-minute free-tier limit)")
    ap.add_argument("--passes", type=int, default=40, help="max rounds; each round retries only the records still missing")
    ap.add_argument("--cooldown", type=int, default=180,
                    help="seconds to wait after a round; grows 1.5x for each round in a row with no progress (max 15 min)")
    ap.add_argument("--max-stalled-rounds", type=int, default=6,
                    help="give up after this many rounds in a row with no progress")
    ap.add_argument("--attempts", type=int, default=2,
                    help="tries per record per round (every try, even a failed one, counts against a daily quota)")
    ap.add_argument("--round-abort-after", type=int, default=3,
                    help="end a round early after this many records in a row fail (they are retried next round)")
    args = ap.parse_args()

    with open(args.input, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if args.limit:
        rows = rows[:args.limit]
    pricing = load_pricing()
    if args.model not in pricing:
        raise SystemExit(f"{args.model} not in config/llm_pricing.json; add its price first.")
    system = build_system(args.prompt)
    estimate(rows, system, pricing, [m for m, v in pricing.items() if v.get("available", True)],
             args.assume_out, args.assume_think)
    if args.estimate_only:
        return
    if not args.yes:
        raise SystemExit("Nothing was sent. Re-run with --yes to call the API.")
    if not config.GEMINI_API_KEY:
        raise SystemExit("GEMINI_API_KEY is empty. Check .env.")

    client = GeminiClient(config.GEMINI_API_KEY, min_interval=args.min_interval, max_retries=args.attempts)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"llm_{Path(args.input).stem}__{args.model}__{args.prompt}.jsonl"
    totals = {"pt": 0, "ot": 0, "tt": 0, "cached": 0}
    final: dict[str, dict] = {}
    state = {"spent": 0.0, "stop": False}
    t0 = time.time()

    def attempt(r) -> dict:
        rec = {"recall_number": r["recall_number"], "model": args.model, "prompt": args.prompt}
        try:
            res = client.generate(args.model, system, build_user(r["product_description"], r["reason_for_recall"]),
                                  thinking_level=args.thinking_level)
        except GeminiQuotaError as exc:
            state["stop"] = True
            state["quota_msg"] = str(exc)
            rec.update(error=str(exc)[:300])
            return rec
        except GeminiError as exc:
            rec.update(error=str(exc)[:300])
            return rec
        totals["pt"] += res.prompt_tokens; totals["ot"] += res.output_tokens; totals["tt"] += res.thinking_tokens
        totals["cached"] += res.cached
        rec.update(prompt_tokens=res.prompt_tokens, output_tokens=res.output_tokens,
                   thinking_tokens=res.thinking_tokens, cached=res.cached)
        if not res.cached:
            state["spent"] += list_cost(pricing, args.model, res.prompt_tokens, res.output_tokens, res.thinking_tokens)
        try:
            rec.update(parse_response(res.text).model_dump())
        except ValueError as exc:                      # model answered, but not in the strict format
            rec.update(error=str(exc), raw=res.text[:300])
        return rec

    pending = list(rows)
    stalled_rounds = 0
    try:
        for rnd in range(1, args.passes + 1):
            before = len(pending)
            still, streak = [], 0
            for idx, r in enumerate(pending):
                rec = attempt(r)
                final[r["recall_number"]] = rec
                if "error" in rec:
                    still.append(r)
                    streak += 1
                else:
                    streak = 0
                if state.get("quota_msg"):
                    print(f"STOPPED: {state['quota_msg']}. Answers received are cached. Run the same command again after "
                          "that time; records already answered are free.")
                    still += pending[idx + 1:]
                    break
                if state["spent"] > args.max_cost_usd:
                    print(f"STOPPED: list cost ${state['spent']:.4f} passed --max-cost-usd {args.max_cost_usd}")
                    state["stop"] = True
                    still += pending[idx + 1:]
                    break
                if streak >= args.round_abort_after:
                    print(f"  {streak} failures in a row, ending round {rnd} early")
                    still += pending[idx + 1:]
                    break
            pending = still
            done = len(rows) - len(pending)
            print(f"Round {rnd}: {done}/{len(rows)} records have valid answers, list cost so far ${state['spent']:.4f}")
            if state["stop"] or not pending:
                break
            stalled_rounds = stalled_rounds + 1 if len(pending) >= before else 0
            if stalled_rounds >= args.max_stalled_rounds:
                print(f"STOPPED: {stalled_rounds} rounds in a row made no progress. The API is still overloaded. "
                      "Answers received are cached; run the same command again later (try a few hours later).")
                break
            if rnd < args.passes:
                wait = int(min(args.cooldown * 1.5 ** stalled_rounds, 900))
                print(f"  {len(pending)} records still missing; waiting {wait}s for the API to recover "
                      f"(press Ctrl+C to stop; progress is saved)")
                time.sleep(wait)
    except KeyboardInterrupt:
        print("\nInterrupted by you. Answers received so far are cached; run the same command to continue.")

    ok = sum(1 for r in rows if "error" not in final.get(r["recall_number"], {"error": 1}))
    errors = len(rows) - ok
    with out_path.open("w", encoding="utf-8") as fh:
        for r in rows:
            if r["recall_number"] in final:
                fh.write(json.dumps(final[r["recall_number"]], ensure_ascii=False) + "\n")

    n = len(rows)
    total_cost = list_cost(pricing, args.model, totals["pt"], totals["ot"], totals["tt"])
    log = config.REPORT_DIR / "llm_cost_log.csv"
    new = not log.exists()
    config.REPORT_DIR.mkdir(exist_ok=True)
    with log.open("a", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["utc_time", "model", "prompt", "records", "valid_json", "errors", "cached", "prompt_tokens",
                        "output_tokens", "thinking_tokens", "list_cost_usd", "list_cost_per_1000_usd", "seconds"])
        w.writerow([datetime.now(timezone.utc).isoformat(timespec="seconds"), args.model, args.prompt, n, ok, errors,
                    totals["cached"], totals["pt"], totals["ot"], totals["tt"], f"{total_cost:.5f}",
                    f"{(1000 * total_cost / max(ok, 1)):.4f}", round(time.time() - t0)])
    print(f"\nResults: {out_path}\nValid JSON: {ok}/{n}, still missing: {errors}, from cache: {totals['cached']}")
    print(f"Tokens: prompt {totals['pt']}, output {totals['ot']}, thinking {totals['tt']} "
          f"(includes cached answers, so this is the cost to reproduce the run; money actually spent this run: "
          f"${state['spent']:.5f} list price)")
    print(f"List-price cost to reproduce: ${total_cost:.5f}  (${(1000 * total_cost / max(ok, 1)):.3f} per 1,000 valid records)")
    print("COMPLETE: all records have valid answers." if not errors else
          "NOT COMPLETE: run the same command again later to fill the missing records (cached ones are free).")


if __name__ == "__main__":
    main()
