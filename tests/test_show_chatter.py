"""Tests for scripts/show_chatter.py. All API responses are mocked."""

from datetime import datetime, timedelta, timezone

import pytest
import requests

from scripts import show_chatter

TODAY = datetime.now(timezone.utc).date()
# A 7-day series that ends the day before yesterday.
LAST_DAY = TODAY - timedelta(days=2)
DAYS = [(LAST_DAY - timedelta(days=n)).isoformat() for n in range(6, -1, -1)]

MENTIONS = [40, 55, 38, 12, 9, 1093, 776]
INDEX = [61, 58, 60, 49, 48, 52, 47]

REPORT = """OPTIMIZED FULL MARKET SCAN - ALL US STOCKS
################################################################################
BUY #1: AAA | Score: 117.6/125
################################################################################
Phase: 2
BUY #2: BBB | Score: 115.4/125
BUY #3: CCC | Score: 99/125
ADDITIONAL BUYS (1 more)
DDD
SELL #1: EEE | Score: 80/110
"""


class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None):
        self.status_code = status_code
        self.payload = payload
        self.headers = headers or {}

    def json(self):
        if self.payload is None:
            raise ValueError("not JSON")
        return self.payload


def series(values, days=DAYS):
    rows = [{"date": d, "value": v} for d, v in zip(days, values)]
    return FakeResponse(payload={"success": True, "data": {"series": rows}})


def refusal(status, code, headers=None, **extra):
    error = {"code": code, "message": "server text", **extra}
    return FakeResponse(status, {"success": False, "error": error}, headers)


def fake_api(mentions=MENTIONS, index=INDEX, days=DAYS):
    def get(url, params, headers, timeout):
        return series(mentions if params["kind"] == "mentions" else index, days)

    return get


@pytest.fixture(autouse=True)
def setup(monkeypatch, tmp_path):
    monkeypatch.setenv("ASSETFEED_API_KEY", "test-key")
    monkeypatch.setattr(show_chatter, "load_dotenv", lambda: None)
    monkeypatch.setattr(show_chatter, "CACHE_FILE", tmp_path / "cache.json")
    report = tmp_path / "report.txt"
    report.write_text(REPORT, encoding="utf-8")
    monkeypatch.setattr(show_chatter, "DEFAULT_REPORT", report)


def patch_get(mocker, side_effect):
    return mocker.patch.object(show_chatter.requests, "get", side_effect=side_effect)


def row(out, ticker):
    return next(line.split() for line in out.splitlines() if line.startswith(ticker))


def test_shows_latest_day_total_and_sentiment(mocker, capsys):
    get = patch_get(mocker, fake_api())

    assert show_chatter.main(["AAPL"]) == 0

    out = capsys.readouterr().out
    assert row(out, "AAPL") == [
        "AAPL",
        "-",
        f"{LAST_DAY:%a}",
        LAST_DAY.isoformat(),
        "776",
        "2,023",
        "47/100",
    ]
    assert "not part of the score" in out
    assert "Requests sent: 2" in out
    assert [c.kwargs["params"] for c in get.call_args_list] == [
        {"class": "stock", "identifier": "AAPL", "kind": "mentions", "days": 7},
        {"class": "stock", "identifier": "AAPL", "kind": "index", "days": 7},
    ]
    for call in get.call_args_list:
        assert call.args == ("https://api.assetfeed.com/api/v2/get_chart_data",)
        assert call.kwargs["headers"] == {"Authorization": "Bearer test-key"}
        assert call.kwargs["timeout"] > 0


def test_reads_the_top_buys_from_the_report(mocker, capsys):
    patch_get(mocker, fake_api())

    assert show_chatter.main(["--top", "2"]) == 0

    out = capsys.readouterr().out
    assert row(out, "AAA")[1] == "117.6"
    assert row(out, "BBB")[1] == "115.4"
    assert "CCC" not in out and "DDD" not in out and "EEE" not in out
    assert "Requests sent: 4" in out


def test_ten_buys_by_default(mocker, tmp_path, capsys):
    lines = [f"BUY #{i}: T{i:02} | Score: 90/125" for i in range(1, 16)]
    path = tmp_path / "long.txt"
    path.write_text("\n".join(lines), encoding="utf-8")
    get = patch_get(mocker, fake_api())

    assert show_chatter.main(["--report", str(path)]) == 0

    assert get.call_count == 20


def test_repeat_run_on_the_same_day_sends_nothing(mocker, capsys):
    get = patch_get(mocker, fake_api())

    show_chatter.main(["AAPL"])
    first = capsys.readouterr().out
    show_chatter.main(["AAPL"])
    second = capsys.readouterr().out

    assert get.call_count == 2
    assert row(second, "AAPL") == row(first, "AAPL")
    assert "Requests sent: 0" in second


def test_cache_from_an_earlier_day_is_not_used(mocker):
    get = patch_get(mocker, fake_api())
    show_chatter.main(["AAPL"])
    old = show_chatter.CACHE_FILE.read_text().replace(
        TODAY.isoformat(), (TODAY - timedelta(days=1)).isoformat()
    )
    show_chatter.CACHE_FILE.write_text(old)

    show_chatter.main(["AAPL"])

    assert get.call_count == 4


def test_unfinished_current_day_is_left_out(mocker, capsys):
    days = [(TODAY - timedelta(days=n)).isoformat() for n in range(6, -1, -1)]
    patch_get(mocker, fake_api(mentions=[10, 10, 10, 10, 10, 10, 3], days=days))

    show_chatter.main(["AAPL"])

    cells = row(capsys.readouterr().out, "AAPL")
    assert cells[3] == days[-2]
    assert cells[4:6] == ["10", "60"]


def test_null_sentiment_is_not_a_zero(mocker, capsys):
    patch_get(mocker, fake_api(index=INDEX[:-1] + [None]))

    show_chatter.main(["AAPL"])

    assert row(capsys.readouterr().out, "AAPL")[-1] == "n/a"


def test_longer_window_can_be_asked_for(mocker, capsys):
    get = patch_get(mocker, fake_api())

    show_chatter.main(["AAPL", "--days", "30"])

    assert get.call_args.kwargs["params"]["days"] == 30
    assert "30d window" in capsys.readouterr().out


@pytest.mark.parametrize(
    "answer, message",
    [
        (refusal(401, "invalid_api_key"), "rejected the key"),
        (refusal(403, "tier_restricted"), "smaller --days"),
        (FakeResponse(403, {"error": "account_blocked"}), "refused this account"),
        (
            refusal(429, "credits_exhausted", resets_at="2027-01-01T00:00:00Z"),
            "no requests left until 2027-01-01T00:00:00Z",
        ),
        (refusal(429, "insufficient_credits"), "no requests left"),
        (
            refusal(429, "rate_limited", headers={"Retry-After": "1800"}),
            "Try again in 30 min",
        ),
        (refusal(429, "too_many_invalid_keys"), "rejected the key"),
        (FakeResponse(500), "did not answer"),
        (requests.ConnectionError("offline"), "did not answer"),
    ],
)
def test_refusal_stops_with_a_clear_message(mocker, capsys, answer, message):
    def get(*args, **kwargs):
        if isinstance(answer, Exception):
            raise answer
        return answer

    calls = patch_get(mocker, get)

    assert show_chatter.main(["AAPL", "MSFT"]) == 1

    captured = capsys.readouterr()
    assert message in captured.err
    assert "server text" not in captured.out + captured.err
    assert calls.call_count == 1
    assert not show_chatter.CACHE_FILE.exists()


def test_results_before_a_refusal_are_kept(mocker, capsys):
    def get(url, params, headers, timeout):
        if params["identifier"] == "MSFT":
            return refusal(429, "credits_exhausted")
        return fake_api()(url, params, headers, timeout)

    patch_get(mocker, get)

    assert show_chatter.main(["AAPL", "MSFT"]) == 1

    assert row(capsys.readouterr().out, "AAPL")[4] == "776"
    assert "AAPL" in show_chatter.CACHE_FILE.read_text()


@pytest.mark.parametrize(
    "bad",
    [
        refusal(422, "unavailable"),
        FakeResponse(payload=None),
        FakeResponse(payload={"success": True, "data": {"series": []}}),
    ],
)
def test_ticker_without_data_is_marked(mocker, capsys, bad):
    def get(url, params, headers, timeout):
        if params["identifier"] == "NODATA":
            return bad
        return fake_api()(url, params, headers, timeout)

    patch_get(mocker, get)

    assert show_chatter.main(["NODATA", "AAPL"]) == 0

    out = capsys.readouterr().out
    assert "no data" in out
    assert row(out, "AAPL")[4] == "776"


def test_missing_key_sends_nothing(mocker, monkeypatch, capsys):
    monkeypatch.delenv("ASSETFEED_API_KEY")
    get = patch_get(mocker, fake_api())

    assert show_chatter.main(["AAPL"]) == 1

    assert "ASSETFEED_API_KEY" in capsys.readouterr().err
    get.assert_not_called()


def test_missing_report_is_explained(mocker, tmp_path, capsys):
    get = patch_get(mocker, fake_api())

    assert show_chatter.main(["--report", str(tmp_path / "none.txt")]) == 1

    assert "report" in capsys.readouterr().err
    get.assert_not_called()
