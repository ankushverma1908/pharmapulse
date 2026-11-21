import requests

from pharmapulse import config
from pharmapulse.openfda import OpenFDAClient, OpenFDAError


class FakeResp:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._body, self.headers, self.text = status, body or {}, headers or {}, "err"

    def json(self):
        return self._body


class FakeSession:
    """Returns queued responses in order; records every call."""
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, params=None, timeout=None):
        self.calls.append(dict(params or {}))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def page(rows, total, skip):
    return FakeResp(200, {"meta": {"results": {"skip": skip, "total": total}}, "results": rows})


def make(tmp_path, responses, **kw):
    return OpenFDAClient(api_key=kw.pop("api_key", ""), cache_dir=tmp_path, min_interval=0,
                         session=FakeSession(responses), sleep=lambda s: None, **kw)


def test_paginates_until_total(tmp_path):
    c = make(tmp_path, [page([{"i": 1}, {"i": 2}], 5, 0), page([{"i": 3}, {"i": 4}], 5, 2), page([{"i": 5}], 5, 4)])
    rows = list(c.paginate("/x", limit=2))
    assert [r["i"] for r in rows] == [1, 2, 3, 4, 5]
    assert [call["skip"] for call in c.session.calls] == [0, 2, 4]


def test_max_records_stops_early(tmp_path):
    c = make(tmp_path, [page([{"i": 1}, {"i": 2}], 100, 0)])
    assert len(list(c.paginate("/x", limit=2, max_records=1))) == 1


def test_retries_on_429_then_succeeds(tmp_path):
    c = make(tmp_path, [FakeResp(429, headers={"Retry-After": "0"}), requests.ConnectionError(), page([{"i": 1}], 1, 0)])
    assert list(c.paginate("/x")) == [{"i": 1}]
    assert c.calls_made == 3


def test_gives_up_after_max_retries(tmp_path):
    c = make(tmp_path, [FakeResp(503)] * 2, max_retries=2)
    try:
        c.get("/x", {})
        assert False, "should have raised"
    except OpenFDAError:
        pass


def test_404_means_no_matches(tmp_path):
    c = make(tmp_path, [FakeResp(404)])
    assert c.get("/x", {"search": "a:b"})["results"] == []


def test_cache_avoids_second_call_and_never_stores_key(tmp_path):
    c = make(tmp_path, [page([{"i": 1}], 1, 0)], api_key="SECRET123")
    c.get("/x", {"limit": 1})
    c.get("/x", {"limit": 1})
    assert c.calls_made == 1 and c.cache_hits == 1
    assert c.session.calls[0]["api_key"] == "SECRET123"
    assert all("SECRET123" not in p.read_text() for p in tmp_path.glob("*.json"))


def test_bad_request_raises(tmp_path):
    c = make(tmp_path, [FakeResp(400)])
    try:
        c.get("/x", {})
        assert False
    except OpenFDAError:
        pass


def test_rate_limit_constant_is_under_240_per_minute():
    assert 60 / config.MIN_INTERVAL_S < 240
