"""Classify recall reasons + extract the active ingredient with Gemini.

Step 1 (free, no API call):  python scripts/classify_recalls.py --input data/work/sample_50.csv --estimate-only
Step 2 (spends money/quota): python scripts/classify_recalls.py --input data/work/sample_50.csv --model gemini-3.1-flash-lite --prompt v1 --yes
Safety: nothing is sent unless you pass --yes; the run stops if list-price cost passes --max-cost-usd.
"""
import _bootstrap  # noqa: F401
import argparse
import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from pharmapulse import config
from pharmapulse.gemini import GeminiClient, GeminiError, list_cost, load_pricing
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
    args = ap.parse_args()

    with open(args.input, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if args.limit:
        rows = rows[:args.limit]
    pricing = load_pricing()
    if args.model not in pricing:
        raise SystemExit(f"{args.model} not in config/llm_pricing.json; add its price first.")
    system = build_system(args.prompt)
    estimate(rows, system, pricing, list(pricing), args.assume_out, args.assume_think)
    if args.estimate_only:
        return
    if not args.yes:
        raise SystemExit("Nothing was sent. Re-run with --yes to call the API.")
    if not config.GEMINI_API_KEY:
        raise SystemExit("GEMINI_API_KEY is empty. Check .env.")

    client = GeminiClient(config.GEMINI_API_KEY)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"llm_{Path(args.input).stem}__{args.model}__{args.prompt}.jsonl"
    totals = {"pt": 0, "ot": 0, "tt": 0, "cached": 0, "errors": 0, "ok": 0}
    spent, t0 = 0.0, time.time()
    with out_path.open("w", encoding="utf-8") as fh:
        for i, r in enumerate(rows, 1):
            rec = {"recall_number": r["recall_number"], "model": args.model, "prompt": args.prompt}
            try:
                res = client.generate(args.model, system, build_user(r["product_description"], r["reason_for_recall"]),
                                      thinking_level=args.thinking_level)
                totals["pt"] += res.prompt_tokens; totals["ot"] += res.output_tokens; totals["tt"] += res.thinking_tokens
                totals["cached"] += res.cached
                rec.update(prompt_tokens=res.prompt_tokens, output_tokens=res.output_tokens,
                           thinking_tokens=res.thinking_tokens, cached=res.cached)
                if not res.cached:
                    spent += list_cost(pricing, args.model, res.prompt_tokens, res.output_tokens, res.thinking_tokens)
                try:
                    rec.update(parse_response(res.text).model_dump()); totals["ok"] += 1
                except ValueError as exc:
                    rec.update(error=str(exc), raw=res.text[:300]); totals["errors"] += 1
            except GeminiError as exc:
                rec.update(error=str(exc)[:300]); totals["errors"] += 1
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if i % 10 == 0 or i == len(rows):
                print(f"  {i}/{len(rows)} done, list cost so far ${spent:.4f}")
            if spent > args.max_cost_usd:
                print(f"STOPPED: list cost ${spent:.4f} passed --max-cost-usd {args.max_cost_usd}")
                break

    n = totals["ok"] + totals["errors"]
    total_cost = list_cost(pricing, args.model, totals["pt"], totals["ot"], totals["tt"])
    log = config.REPORT_DIR / "llm_cost_log.csv"
    new = not log.exists()
    config.REPORT_DIR.mkdir(exist_ok=True)
    with log.open("a", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["utc_time", "model", "prompt", "records", "valid_json", "errors", "cached", "prompt_tokens",
                        "output_tokens", "thinking_tokens", "list_cost_usd", "list_cost_per_1000_usd", "seconds"])
        w.writerow([datetime.now(timezone.utc).isoformat(timespec="seconds"), args.model, args.prompt, n,
                    totals["ok"], totals["errors"], totals["cached"], totals["pt"], totals["ot"], totals["tt"],
                    f"{total_cost:.5f}", f"{(1000 * total_cost / n) if n else 0:.4f}", round(time.time() - t0)])
    print(f"\nResults: {out_path}\nValid JSON: {totals['ok']}/{n}, errors: {totals['errors']}, from cache: {totals['cached']}")
    print(f"Tokens: prompt {totals['pt']}, output {totals['ot']}, thinking {totals['tt']} "
          f"(includes {totals['cached']} cached answers, so this is the cost to reproduce the run; "
          f"money actually spent this run: ${spent:.5f} list price)")
    print(f"List-price cost: ${total_cost:.5f}  (${(1000 * total_cost / n) if n else 0:.3f} per 1,000 records)")
    print(f"Cost log appended: {log}")


if __name__ == "__main__":
    main()
