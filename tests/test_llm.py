import json

import pytest
import requests

from pharmapulse.gemini import GeminiClient, GeminiError, GeminiQuotaError, list_cost, load_pricing
from pharmapulse.llm_schema import MAX_REASON_CHARS, build_system, build_user, parse_response


class Resp:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._b, self.headers, self.text = status, body or {}, headers or {}, "err"

    def json(self):
        return self._b


class Sess:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "json": json})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def ok_body(text, pt=100, ot=20, tt=0):
    return {"candidates": [{"content": {"parts": [{"text": text}]}}],
            "usageMetadata": {"promptTokenCount": pt, "candidatesTokenCount": ot, "thoughtsTokenCount": tt}}


GOOD = json.dumps({"reason_category": "sterility", "active_ingredient": " Examplamine  ", "confidence": "high"})


def client(tmp_path, responses):
    return GeminiClient("SECRETKEY", cache_path=tmp_path / "c.sqlite", session=Sess(responses),
                        min_interval=0, sleep=lambda s: None)


# ---- output validation ----
def test_parse_valid_and_normalises_ingredient():
    r = parse_response(GOOD)
    assert r.reason_category == "sterility" and r.active_ingredient == "examplamine"


def test_parse_accepts_code_fences_and_null_ingredient():
    r = parse_response('```json\n{"reason_category":"other","active_ingredient":null,"confidence":"low"}\n```')
    assert r.active_ingredient is None


@pytest.mark.parametrize("bad", ['{"reason_category":"poison","active_ingredient":null,"confidence":"low"}',
                                 '{"reason_category":"other"}', "not json", "", '[1,2]'])
def test_parse_rejects_invalid(bad):
    with pytest.raises(ValueError):
        parse_response(bad)


def test_user_prompt_input_is_capped():
    assert len(build_user("x" * 5000, "y" * 5000)) < 1200
    assert len("y" * 5000) > MAX_REASON_CHARS


def test_prompt_versions_differ_and_unknown_fails():
    assert len(build_system("v2")) > len(build_system("v1"))
    with pytest.raises(ValueError):
        build_system("v9")


# ---- client ----
def test_cache_avoids_second_call_and_key_not_stored(tmp_path):
    c = client(tmp_path, [Resp(200, ok_body(GOOD))])
    a = c.generate("m", "sys", "usr")
    b = c.generate("m", "sys", "usr")
    assert not a.cached and b.cached and c.calls_made == 1
    assert c.session.calls[0]["headers"]["x-goog-api-key"] == "SECRETKEY"
    assert "SECRETKEY" not in c.session.calls[0]["url"]
    assert "SECRETKEY" not in (tmp_path / "c.sqlite").read_bytes().decode("latin-1")


def test_retries_on_429_and_connection_error(tmp_path):
    c = client(tmp_path, [Resp(429, headers={"Retry-After": "0"}), requests.ConnectionError(), Resp(200, ok_body(GOOD))])
    assert c.generate("m", "s", "u").text == GOOD and c.calls_made == 3


def test_bad_request_raises_and_empty_candidates_raises(tmp_path):
    with pytest.raises(GeminiError):
        client(tmp_path, [Resp(400)]).generate("m", "s", "u")
    with pytest.raises(GeminiError):
        client(tmp_path, [Resp(200, {"candidates": []})]).generate("m", "s", "u")


def test_empty_key_rejected(tmp_path):
    with pytest.raises(GeminiError):
        GeminiClient("", cache_path=tmp_path / "c.sqlite")


def test_usage_tokens_recorded(tmp_path):
    r = client(tmp_path, [Resp(200, ok_body(GOOD, pt=500, ot=30, tt=200))]).generate("m", "s", "u")
    assert (r.prompt_tokens, r.output_tokens, r.thinking_tokens) == (500, 30, 200)


# ---- cost ----
def test_cost_math_counts_thinking_as_output():
    p = {"m": {"input_per_m": 1.0, "output_per_m": 10.0}}
    assert list_cost(p, "m", 1_000_000, 100_000, 100_000) == pytest.approx(1.0 + 2.0)


def test_pricing_file_loads_and_is_sane():
    p = load_pricing()
    assert "gemini-3.1-flash-lite" in p
    assert all(v["output_per_m"] >= v["input_per_m"] > 0 for v in p.values())


def test_gave_up_message_names_the_last_problem(tmp_path):
    c = GeminiClient("K", cache_path=tmp_path / "c.sqlite", session=Sess([Resp(503)] * 2), min_interval=0,
                     max_retries=2, sleep=lambda s: None)
    with pytest.raises(GeminiError) as exc:
        c.generate("m", "s", "u")
    assert "HTTP 503" in str(exc.value)


def test_retry_messages_are_logged_so_a_stall_is_visible(tmp_path):
    msgs = []
    c = GeminiClient("K", cache_path=tmp_path / "c.sqlite", session=Sess([Resp(429), Resp(200, ok_body(GOOD))]),
                     min_interval=0, sleep=lambda s: None, log=msgs.append)
    c.generate("m", "s", "u")
    assert len(msgs) == 1 and "429" in msgs[0] and "attempt 1" in msgs[0]


def test_daily_quota_429_stops_immediately_without_retrying(tmp_path):
    body = Resp(429)
    body.text = 'Quota exceeded ... GenerateRequestsPerDayPerProjectPerModel-FreeTier ... Please retry in 3h58m59.3s.'
    c = client(tmp_path, [body, Resp(200, ok_body(GOOD))])
    with pytest.raises(GeminiQuotaError) as exc:
        c.generate("m", "s", "u")
    assert c.calls_made == 1 and "3h58m59.3s" in str(exc.value)


def test_per_minute_429_is_still_retried(tmp_path):
    c = client(tmp_path, [Resp(429), Resp(200, ok_body(GOOD))])
    assert c.generate("m", "s", "u").text == GOOD and c.calls_made == 2
