from datetime import date
from pathlib import Path

import fakeredis
import httpx
import pytest
from fastapi.testclient import TestClient

from app.caching.http import get_response_cache
from app.caching.store import ResponseCache
from app.db import get_session_factory
from app.ingest.adapters.tcmb import TcmbRates
from app.ingest.backfill import backfill_tcmb
from app.main import app

pytestmark = pytest.mark.integration

FIXTURE = (Path(__file__).parent / "fixtures" / "tcmb_today.xml").read_bytes()


def bulletin_for(day: date, usd: str) -> bytes:
    return (
        f'<Tarih_Date Tarih="{day:%d.%m.%Y}" Bulten_No="x">'
        f'<Currency CurrencyCode="USD"><Unit>1</Unit><Isim>ABD DOLARI</Isim>'
        f"<CurrencyName>US DOLLAR</CurrencyName><ForexBuying>{usd}</ForexBuying>"
        f"</Currency></Tarih_Date>"
    ).encode()


@pytest.fixture
def client(session_factory):
    with session_factory() as session:
        TcmbRates().store(session, TcmbRates().parse(FIXTURE).records)
        session.commit()
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_response_cache] = lambda: ResponseCache(fakeredis.FakeRedis())
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_store_is_idempotent(session_factory) -> None:
    records = TcmbRates().parse(FIXTURE).records
    with session_factory() as session:
        assert TcmbRates().store(session, records) == 3
        assert TcmbRates().store(session, records) == 0


def test_rates_returns_the_bulletin_with_decimal_strings(client: TestClient) -> None:
    body = client.get("/v1/fx/rates?date=2026-12-31").json()

    assert body["bulletin_date"] == "2026-12-31"
    assert [r["currency_code"] for r in body["rates"]] == ["JPY", "USD", "XDR"]
    usd = body["rates"][1]
    assert usd["forex_buying"] == "51.599300"
    assert body["rates"][2]["forex_selling"] is None


def test_a_weekend_falls_back_to_the_last_bulletin(client: TestClient) -> None:
    # 2027-01-02 is a Saturday.
    assert client.get("/v1/fx/rates?date=2027-01-02").json()["bulletin_date"] == "2026-12-31"


def test_rates_can_be_filtered_by_code(client: TestClient) -> None:
    body = client.get("/v1/fx/rates?date=2026-12-31&codes=usd, jpy").json()
    assert [r["currency_code"] for r in body["rates"]] == ["JPY", "USD"]


def test_no_bulletin_before_the_data_is_404(client: TestClient) -> None:
    assert client.get("/v1/fx/rates?date=2020-01-01").status_code == 404


@pytest.mark.parametrize(
    "query",
    [
        "/v1/fx/rates?codes=US",
        "/v1/fx/rates?codes=,",
        "/v1/fx/rates?codes="
        + ",".join(f"A{chr(65 + i // 26)}{chr(65 + i % 26)}" for i in range(31)),
        "/v1/fx/rates?date=31.12.2026",
        "/v1/fx/US1/history",
        "/v1/fx/USD/history?since=2026-12-31&until=2026-01-01",
        "/v1/fx/USD/history?since=2000-01-01&until=2026-12-31",
    ],
)
def test_invalid_requests_are_rejected(client: TestClient, query: str) -> None:
    assert client.get(query).status_code == 422


def test_backfill_skips_weekends_and_counts_holidays(session_factory) -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        if request.url.path.endswith("01012027.xml"):  # New Year's Day: no bulletin
            return httpx.Response(404)
        day = date(
            int(request.url.path[-8:-4]),
            int(request.url.path[-10:-8]),
            int(request.url.path[-12:-10]),
        )
        return httpx.Response(200, content=bulletin_for(day, f"51.{day.day:02d}"))

    bumped: list[str] = []
    result = backfill_tcmb(
        session_factory,
        days=7,
        today=date(2027, 1, 3),  # Sunday; the window is 28 Dec – 3 Jan
        client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler)),
        on_change=bumped.append,
        sleep=lambda _: None,
    )

    assert len(requested) == 5  # Mon–Fri only
    assert (result.fetched, result.missing, result.failed, result.changed) == (4, 1, 0, 4)
    assert bumped == ["fx"]


def test_history_is_oldest_first(session_factory, client: TestClient) -> None:
    with session_factory() as session:
        for day, usd in [(date(2026, 12, 29), "51.40"), (date(2026, 12, 30), "51.50")]:
            TcmbRates().store(session, TcmbRates().parse(bulletin_for(day, usd)).records)
        session.commit()

    body = client.get("/v1/fx/usd/history?since=2026-12-01&until=2026-12-31").json()

    assert body["currency_code"] == "USD"
    assert [p["bulletin_date"] for p in body["items"]] == [
        "2026-12-29",
        "2026-12-30",
        "2026-12-31",
    ]
    assert body["items"][-1]["forex_buying"] == "51.599300"
