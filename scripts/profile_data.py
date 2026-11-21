"""Run data-quality checks on data/raw/*.jsonl and write reports/data_quality.json."""
import _bootstrap  # noqa: F401
import json

from pharmapulse import config, quality


def load(name):
    p = config.RAW_DIR / f"{name}.jsonl"
    if not p.exists():
        return []
    return [json.loads(line) for line in p.open(encoding="utf-8")]


def main():
    report = {"enforcement": quality.check_enforcement(load("enforcement")),
              "shortages": quality.check_shortages(load("shortages"))}
    config.REPORT_DIR.mkdir(exist_ok=True)
    (config.REPORT_DIR / "data_quality.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
