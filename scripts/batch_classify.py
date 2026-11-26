"""Run the frozen prompt over ALL recalls with the Gemini Batch API (half price, needs a billing-enabled key).

Steps (nothing is sent until you run `submit --yes`):
  python scripts/batch_classify.py prepare --input data/work/all_recalls.csv      # builds files + shows cost, sends nothing
  python scripts/batch_classify.py submit --next --yes                            # uploads + creates ONE job (not idempotent!)
  python scripts/batch_classify.py status                                         # poll
  python scripts/batch_classify.py collect                                        # download + parse -> data/work/llm_full__<model>__<prompt>.jsonl
Job names are stored in data/work/batch/state.json so a re-run can never create a duplicate paid job by accident.
"""
import _bootstrap  # noqa: F401
import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from pharmapulse import config
from pharmapulse.batch import (TERMINAL, build_line, create_job, download_text, get_job, parse_output_text,
                               split_chunks, upload_file, batch_cost)
from pharmapulse.gemini import load_pricing
from pharmapulse.llm_schema import build_system, build_user

# Measured on the 100 hand-labelled recalls with prompt v2 (your run): tokens per record.
MEASURED_IN, MEASURED_OUT = 914.4, 36.25


def load_state(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def save_state(p: Path, st: dict):
    p.write_text(json.dumps(st, indent=2), encoding="utf-8")


def make_client():
    if not config.GEMINI_API_KEY:
        sys.exit("GEMINI_API_KEY is empty. Check .env.")
    from google import genai
    return genai.Client(api_key=config.GEMINI_API_KEY)


def cmd_prepare(a):
    d = Path(a.dir)
    d.mkdir(parents=True, exist_ok=True)
    sp = d / "state.json"
    st = load_state(sp)
    if any(c.get("job") for c in st.get("chunks", {}).values()) and not a.force:
        sys.exit("A batch job already exists in state.json. Re-preparing could lose its name and create a duplicate "
                 "paid job. Use --force only if you are sure.")
    rows = list(csv.DictReader(open(a.input, encoding="utf-8", newline="")))
    if a.limit:
        rows = rows[:a.limit]
    system = build_system(a.prompt)
    chunks = split_chunks(rows, a.chunk_size)
    price = load_pricing()[a.model]
    st = {"model": a.model, "prompt": a.prompt, "input": a.input, "records": len(rows), "chunks": {}}
    rough_in = 0
    for i, ch in enumerate(chunks):
        f = d / f"batch_{i:03d}.jsonl"
        with f.open("w", encoding="utf-8") as fh:
            for r in ch:
                user = build_user(r["product_description"], r["reason_for_recall"])
                rough_in += (len(system) + len(user)) // 4
                fh.write(build_line(r["recall_number"], system, user) + "\n")
        st["chunks"][f"{i:03d}"] = {"file": str(f), "records": len(ch), "job": None, "state": None, "collected": False}
    save_state(sp, st)
    n = len(rows)
    in_m, out_m = MEASURED_IN * n, MEASURED_OUT * n
    print(f"\nPrepared {n} records in {len(chunks)} file(s) under {d} (prompt {a.prompt}, model {a.model}). NOTHING was sent.")
    print(f"\nCOST ESTIMATE (batch = 50% of standard; prices from config/llm_pricing.json, unverified since 2026-06):")
    print(f"  from your measured tokens/record ({MEASURED_IN:.0f} in, {MEASURED_OUT:.0f} out): "
          f"${batch_cost(price, in_m, out_m):.2f}   (standard price would be ${2 * batch_cost(price, in_m, out_m):.2f})")
    print(f"  from a rough characters/4 count of these files: ${batch_cost(price, rough_in, MEASURED_OUT * n):.2f}")
    print(f"  tokens queued per file ~ {in_m / len(chunks):,.0f}; the Tier-1 queue limit shown in Google's docs for this model "
          f"is 10,000,000 queued batch tokens in total, so keep at most 2 jobs queued.")


def refresh(client, st, sp):
    for k, c in st["chunks"].items():
        if c.get("job") and c.get("state") not in TERMINAL:
            c["state"], c["dest"], err = get_job(client, c["job"])
            if err:
                c["error"] = str(err)[:200]
    save_state(sp, st)


def cmd_submit(a):
    sp = Path(a.dir) / "state.json"
    st = load_state(sp)
    if not st:
        sys.exit("Run `prepare` first.")
    if not a.yes:
        sys.exit("Nothing was sent. Re-run with --yes to upload and create a (paid, non-repeatable) batch job.")
    client = make_client()
    refresh(client, st, sp)
    active = [k for k, c in st["chunks"].items() if c.get("job") and c.get("state") not in TERMINAL]
    if len(active) >= a.max_queued:
        sys.exit(f"{len(active)} job(s) already queued/running ({active}); wait for them (max {a.max_queued}).")
    todo = [k for k, c in st["chunks"].items() if not c.get("job")]
    pick = [a.chunk] if a.chunk else todo[:1]
    if not pick or pick[0] not in st["chunks"] or st["chunks"][pick[0]].get("job"):
        sys.exit("No unsubmitted chunk to send (or that chunk already has a job).")
    k = pick[0]
    c = st["chunks"][k]
    try:
        name = upload_file(client, c["file"], f"pharmapulse-{st['prompt']}-{k}")
        c["uploaded_file"] = name
        save_state(sp, st)
        job = create_job(client, st["model"], name, f"pharmapulse-{st['prompt']}-{k}")
    except Exception as exc:                      # SDK errors; SystemExit/KeyboardInterrupt are not caught
        msg = str(exc)
        hint = ""
        if "FAILED_PRECONDITION" in msg or "billing" in msg.lower():
            hint = ("\nThis often means the Batch API needs a billing-enabled (paid-tier) Google project, which "
                    "cannot be confirmed from the message alone. In Google AI Studio, open Rate Limit and check "
                    "that it no longer says 'Free tier'.")
        sys.exit(f"Submit failed. Nothing was created, so nothing was charged. Google said: {msg[:300]}{hint}")
    c["job"], c["state"] = job, "JOB_STATE_PENDING"
    c["submitted_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    save_state(sp, st)
    print(f"Submitted chunk {k} ({c['records']} records) as {job}. Check progress with `status`.")


def cmd_status(a):
    sp = Path(a.dir) / "state.json"
    st = load_state(sp)
    if not st:
        sys.exit("Nothing prepared yet.")
    client = make_client()
    refresh(client, st, sp)
    print(f"{'chunk':6} {'records':>8}  {'state':22} job")
    for k, c in st["chunks"].items():
        print(f"{k:6} {c['records']:>8}  {str(c.get('state') or 'not submitted'):22} {c.get('job') or ''}")


def cmd_collect(a):
    sp = Path(a.dir) / "state.json"
    st = load_state(sp)
    client = make_client()
    refresh(client, st, sp)
    recs = []
    for k, c in st["chunks"].items():
        if c.get("state") != "JOB_STATE_SUCCEEDED" or not c.get("dest"):
            print(f"chunk {k}: not finished (state {c.get('state')})")
            continue
        text = download_text(client, c["dest"])
        (Path(a.dir) / f"results_{k}.jsonl").write_text(text, encoding="utf-8")
        recs += parse_output_text(text)
        c["collected"] = True
    save_state(sp, st)
    out = Path(a.out or f"data/work/llm_full__{st['model']}__{st['prompt']}.jsonl")
    with out.open("w", encoding="utf-8") as fh:
        for r in recs:
            r.update(model=st["model"], prompt=st["prompt"], batch=True)
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    ok = sum(1 for r in recs if "error" not in r)
    pt, ot, tt = (sum(r.get(k, 0) for r in recs) for k in ("prompt_tokens", "output_tokens", "thinking_tokens"))
    price = load_pricing()[st["model"]]
    cost = batch_cost(price, pt, ot, tt)
    print(f"\nCollected {len(recs)} of {st['records']} expected records -> {out}")
    print(f"Valid JSON: {ok}/{len(recs)}; tokens: prompt {pt}, output {ot}, thinking {tt}")
    print(f"Batch list-price cost (50% of standard): ${cost:.4f}  (${1000 * cost / max(ok, 1):.3f} per 1,000 valid records)")
    log = config.REPORT_DIR / "llm_cost_log.csv"
    new = not log.exists()
    config.REPORT_DIR.mkdir(exist_ok=True)
    with log.open("a", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["utc_time", "model", "prompt", "records", "valid_json", "errors", "cached", "prompt_tokens",
                        "output_tokens", "thinking_tokens", "list_cost_usd", "list_cost_per_1000_usd", "seconds"])
        w.writerow([datetime.now(timezone.utc).isoformat(timespec="seconds"), st["model"] + " (batch)", st["prompt"],
                    len(recs), ok, len(recs) - ok, 0, pt, ot, tt, f"{cost:.5f}", f"{1000 * cost / max(ok, 1):.4f}", ""])
    if a.compare_with:
        ref = {}
        for line in open(a.compare_with, encoding="utf-8"):
            r = json.loads(line)
            if "reason_category" in r:
                ref[r["recall_number"]] = r
        both = [r for r in recs if "error" not in r and r["recall_number"] in ref]
        same = sum(r["reason_category"] == ref[r["recall_number"]]["reason_category"] for r in both)
        print(f"\nPROBE CHECK vs the live (non-batch) answers: same category on {same}/{len(both)} overlapping records")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="data/work/batch")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--input", required=True)
    p.add_argument("--model", default="gemini-3.1-flash-lite")
    p.add_argument("--prompt", default="v2", choices=["v1", "v2"])
    p.add_argument("--chunk-size", type=int, default=3700)
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_prepare)
    s = sub.add_parser("submit")
    s.add_argument("--chunk", default=None, help="chunk id like 000 (default: next unsubmitted)")
    s.add_argument("--next", action="store_true")
    s.add_argument("--max-queued", type=int, default=2)
    s.add_argument("--yes", action="store_true")
    s.set_defaults(fn=cmd_submit)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    c = sub.add_parser("collect")
    c.add_argument("--out", default=None)
    c.add_argument("--compare-with", default=None)
    c.set_defaults(fn=cmd_collect)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
