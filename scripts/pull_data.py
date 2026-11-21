"""Reproducible pull of openFDA recalls + shortages -> data/raw/*.jsonl + manifest.json.

Usage (PowerShell):
  python scripts/pull_data.py --max-records 200        # quick test
  python scripts/pull_data.py                          # full pull
  python scripts/pull_data.py --refresh                # ignore cache, re-download
"""
import _bootstrap  # noqa: F401
import argparse
import json
from datetime import datetime, timezone

from pharmapulse import config
from pharmapulse.openfda import OpenFDAClient


def pull(client: OpenFDAClient, name: str, max_records):
    out_file = config.RAW_DIR / f"{name}.jsonl"
    n = 0
    with out_file.open("w", encoding="utf-8") as f:
        for rec in client.paginate(config.ENDPOINTS[name], sort=config.SORTS.get(name),
                                   max_records=max_records):
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
    meta = client.last_meta or {}
    reported = meta.get("results", {}).get("total")
    info = {"records_written": n, "total_reported_by_api": reported,
            "api_last_updated": meta.get("last_updated"),
            "terms": meta.get("terms"), "license": meta.get("license"),
            "complete": (max_records is None and reported == n)}
    if max_records is None and reported is not None and reported != n:
        print(f"WARNING {name}: wrote {n} but API reported {reported}")
    return info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--endpoint", choices=["all", "enforcement", "shortages"], default="all")
    ap.add_argument("--max-records", type=int, default=None)
    ap.add_argument("--refresh", action="store_true", help="bypass the local cache")
    args = ap.parse_args()

    config.RAW_DIR.mkdir(parents=True, exist_ok=True)
    client = OpenFDAClient(use_cache=not args.refresh)
    names = ["enforcement", "shortages"] if args.endpoint == "all" else [args.endpoint]

    manifest_path = config.RAW_DIR / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"endpoints": {}}
    manifest["pull_date_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    manifest["api_key_used"] = bool(client.api_key)
    for name in names:
        print(f"Pulling {name} ...")
        manifest["endpoints"][name] = pull(client, name, args.max_records)
        print(f"  {manifest['endpoints'][name]}")
    manifest["http_calls_this_run"] = client.calls_made
    manifest["cache_hits_this_run"] = client.cache_hits
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Manifest written to {manifest_path}")


if __name__ == "__main__":
    main()
