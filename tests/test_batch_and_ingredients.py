import csv
import json
import sys
from pathlib import Path

import pytest

from pharmapulse import config
from pharmapulse.batch import (BATCH_PRICE_MULTIPLIER, GEN_CONFIG, batch_cost, build_line, parse_output_line,
                               split_chunks)
from pharmapulse.gemini import GeminiClient
from pharmapulse.ingredients import compare, ingredient_set
from pharmapulse.llm_schema import build_system, build_user

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import batch_classify  # noqa: E402

GOOD = json.dumps({"reason_category": "sterility", "active_ingredient": "Examplamine", "confidence": "high"})


def out_line(key, text=GOOD, pt=900, ot=30):
    return json.dumps({"key": key, "response": {"candidates": [{"content": {"parts": [{"text": text}]}}],
                                                "usageMetadata": {"promptTokenCount": pt, "candidatesTokenCount": ot}}})


# ---- pure helpers ----
def test_build_line_has_key_and_frozen_prompt():
    line = json.loads(build_line("D-1", build_system("v2"), build_user("Drug tabs", "Reason")))
    assert line["key"] == "D-1"
    assert line["request"]["systemInstruction"]["parts"][0]["text"] == build_system("v2")
    assert "Reason for recall: Reason" in line["request"]["contents"][0]["parts"][0]["text"]


def test_batch_generation_config_matches_live_client(tmp_path):
    class R:
        status_code = 200; headers = {}; text = ""
        def json(self): return {"candidates": [{"content": {"parts": [{"text": GOOD}]}}], "usageMetadata": {}}
    class S:
        def post(self, url, headers=None, json=None, timeout=None):
            self.body = json
            return R()
    s = S()
    GeminiClient("K", cache_path=tmp_path / "c.sqlite", session=s, min_interval=0).generate("m", "sys", "usr")
    assert s.body["generationConfig"] == GEN_CONFIG        # same temperature / limits / JSON mode


def test_split_chunks():
    assert [len(c) for c in split_chunks(list(range(10)), 4)] == [4, 4, 2]
    with pytest.raises(ValueError):
        split_chunks([1], 0)


def test_parse_output_variants():
    ok = parse_output_line(out_line("D-1"))
    assert ok["recall_number"] == "D-1" and ok["reason_category"] == "sterility" and ok["active_ingredient"] == "examplamine"
    assert ok["prompt_tokens"] == 900 and ok["output_tokens"] == 30
    assert "error" in parse_output_line(out_line("D-2", text="not json"))
    assert "error" in parse_output_line(json.dumps({"key": "D-3", "error": {"code": 500}}))
    assert "no candidates" in parse_output_line(json.dumps({"key": "D-4", "response": {"candidates": []}}))["error"]


def test_batch_cost_is_half_of_standard():
    p = {"input_per_m": 0.25, "output_per_m": 1.5}
    std = (1_000_000 * 0.25 + 100_000 * 1.5) / 1e6
    assert batch_cost(p, 1_000_000, 100_000) == pytest.approx(std * BATCH_PRICE_MULTIPLIER)


# ---- ingredient comparison ----
@pytest.mark.parametrize("model,official,verdict", [
    ("metformin", "METFORMIN HYDROCHLORIDE", "exact"),
    ("sodium chloride", "SODIUM CHLORIDE", "exact"),
    ("benzalkonium", "BENZALKONIUM CHLORIDE", "exact"),
    ("chlorhexidine / isopropyl alcohol", "CHLORHEXIDINE GLUCONATE AND ISOPROPYL ALCOHOL", "exact"),
    ("bupivacaine", "BUPIVACAINE HYDROCHLORIDE AND EPINEPHRINE BITARTRATE", "partial"),
    ("aspirin", "IBUPROFEN", "none"),
    (None, "IBUPROFEN", "model_none"),
    ("none", "IBUPROFEN", "model_none")])
def test_ingredient_compare(model, official, verdict):
    assert compare(model, official) == verdict


def test_ingredient_set_salt_only_drug_keeps_name():
    assert ingredient_set("Sodium Chloride Injection, USP") == frozenset({"sodium chloride"})


# ---- the whole batch workflow with a fake SDK client ----
def test_full_batch_workflow(tmp_path, monkeypatch, capsys):
    rows = [{"recall_number": f"D-{i}", "product_description": f"Drug{i}", "reason_for_recall": "Lack of assurance of sterility"}
            for i in range(5)]
    inp = tmp_path / "in.csv"
    with inp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)

    store = {}
    created = []
    state = {"v": "JOB_STATE_PENDING"}

    class Files:
        def upload(self, file, config):
            store["up"] = Path(file).read_text(encoding="utf-8")
            return type("F", (), {"name": "files/up1"})()
        def download(self, file):
            keys = [json.loads(l)["key"] for l in store["up"].splitlines()]
            return "\n".join(out_line(k) for k in keys).encode("utf-8")

    class Batches:
        def create(self, model, src, config):
            created.append((model, src))
            return type("J", (), {"name": "batches/b1"})()
        def get(self, name):
            dest = type("D", (), {"file_name": "files/out1"})() if state["v"] == "JOB_STATE_SUCCEEDED" else None
            return type("J", (), {"state": type("S", (), {"name": state["v"]})(), "dest": dest, "error": None})()

    fake = type("C", (), {"files": Files(), "batches": Batches()})()
    monkeypatch.setattr(batch_classify, "make_client", lambda: fake)
    monkeypatch.setattr(config, "REPORT_DIR", tmp_path / "reports")
    d = str(tmp_path / "batch")

    def run(*argv):
        monkeypatch.setattr(sys, "argv", ["batch_classify.py", "--dir", d, *argv])
        batch_classify.main()

    run("prepare", "--input", str(inp), "--chunk-size", "3")
    assert len(list((tmp_path / "batch").glob("batch_*.jsonl"))) == 2          # 5 records -> chunks of 3 + 2
    with pytest.raises(SystemExit):                                              # no --yes -> nothing is sent
        run("submit")
    assert created == []
    run("submit", "--yes")
    assert len(created) == 1 and created[0][0] == "gemini-3.1-flash-lite"
    with pytest.raises(SystemExit) as exc:                                       # queue limit reached -> refuses
        run("submit", "--yes", "--max-queued", "1")
    assert "already queued" in str(exc.value) and len(created) == 1
    with pytest.raises(SystemExit):
        run("prepare", "--input", str(inp))                                      # would lose the job name
    state["v"] = "JOB_STATE_SUCCEEDED"
    out = tmp_path / "full.jsonl"
    run("collect", "--out", str(out))
    got = [json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()]
    assert len(got) == 3 and all(g["reason_category"] == "sterility" and g["batch"] for g in got)
    assert (tmp_path / "reports" / "llm_cost_log.csv").exists()


def test_submit_failure_gives_a_friendly_message_and_creates_no_job(tmp_path, monkeypatch):
    inp = tmp_path / "in.csv"
    inp.write_text("recall_number,product_description,reason_for_recall\nD-1,Drug,Reason\n", encoding="utf-8")

    class Files:
        def upload(self, file, config):
            return type("F", (), {"name": "files/up1"})()

    class Batches:
        def create(self, model, src, config):
            raise RuntimeError("400 FAILED_PRECONDITION. Precondition check failed.")

    fake = type("C", (), {"files": Files(), "batches": Batches()})()
    monkeypatch.setattr(batch_classify, "make_client", lambda: fake)
    d = str(tmp_path / "b")

    def run(*argv):
        monkeypatch.setattr(sys, "argv", ["batch_classify.py", "--dir", d, *argv])
        batch_classify.main()

    run("prepare", "--input", str(inp))
    with pytest.raises(SystemExit) as exc:
        run("submit", "--yes")
    assert "nothing was charged" in str(exc.value) and "Free tier" in str(exc.value)
    st = json.loads((tmp_path / "b" / "state.json").read_text())
    assert st["chunks"]["000"]["job"] is None            # no job recorded, so a retry is safe
