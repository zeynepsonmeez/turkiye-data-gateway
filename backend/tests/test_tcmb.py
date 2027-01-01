from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.ingest.adapters.tcmb import TcmbRates, archive_url
from app.ingest.base import ParseError

FIXTURE = (Path(__file__).parent / "fixtures" / "tcmb_today.xml").read_bytes()


def test_parse_reads_the_bulletin() -> None:
    result = TcmbRates().parse(FIXTURE)

    assert result.rejected == 0
    assert [r.currency_code for r in result.records] == ["USD", "JPY", "XDR"]
    assert {r.bulletin_date for r in result.records} == {date(2026, 12, 31)}
    assert {r.bulletin_no for r in result.records} == {"2026/248"}


def test_rates_are_exact_decimals_with_their_unit() -> None:
    usd, jpy, _ = TcmbRates().parse(FIXTURE).records

    assert usd.forex_buying == Decimal("51.5993")
    assert usd.banknote_selling == Decimal("51.7698")
    assert (jpy.unit, jpy.forex_selling) == (100, Decimal("31.8877"))


def test_empty_fields_become_none() -> None:
    xdr = TcmbRates().parse(FIXTURE).records[2]

    assert xdr.forex_buying == Decimal("68.3970")
    assert (xdr.forex_selling, xdr.banknote_buying, xdr.banknote_selling) == (None, None, None)


def currency(code: str = "USD", unit: str = "1", buying: str = "51.5") -> str:
    return (
        f'<Currency CurrencyCode="{code}"><Unit>{unit}</Unit><Isim>X</Isim>'
        f"<CurrencyName>X</CurrencyName><ForexBuying>{buying}</ForexBuying></Currency>"
    )


def bulletin(*currencies: str, tarih: str = "31.12.2026") -> bytes:
    return f'<Tarih_Date Tarih="{tarih}" Bulten_No="1">{"".join(currencies)}</Tarih_Date>'.encode()


def test_invalid_currencies_are_rejected_one_by_one() -> None:
    result = TcmbRates().parse(
        bulletin(
            currency(),
            currency(code="usd"),
            currency(unit="0"),
            currency(buying="-1"),
            currency(buying="NaN"),
            currency(buying="abc"),
        )
    )

    assert len(result.records) == 1
    assert result.rejected == 5


@pytest.mark.parametrize(
    "raw",
    [
        b"<html>maintenance</html>",
        b"not xml at all",
        bulletin(currency(), tarih="2026-12-31"),
        # XML external entity (XXE): must be refused, not resolved.
        b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        b'<Tarih_Date Tarih="31.12.2026"><Currency CurrencyCode="USD"><Isim>&x;</Isim>'
        b"</Currency></Tarih_Date>",
        # Entity expansion ("billion laughs").
        b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaaaaaaaa">'
        b'<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]><Tarih_Date Tarih="31.12.2026">&b;'
        b"</Tarih_Date>",
    ],
)
def test_unexpected_or_hostile_xml_is_refused(raw: bytes) -> None:
    with pytest.raises(ParseError):
        TcmbRates().parse(raw)


def test_archive_url_format() -> None:
    assert archive_url(date(2026, 1, 5)) == "https://www.tcmb.gov.tr/kurlar/202601/05012026.xml"


EMPTY_BULLETIN = (
    b'<?xml version="1.0"?><Tarih_Date Tarih="31.12.2026" Bulten_No="2026/248"></Tarih_Date>'
)
INVALID_BULLETIN = (
    b'<?xml version="1.0"?><Tarih_Date Tarih="31.12.2026" Bulten_No="2026/248">'
    b'<Currency CurrencyCode="??"><Unit>x</Unit></Currency></Tarih_Date>'
)


@pytest.mark.parametrize("raw", [EMPTY_BULLETIN, INVALID_BULLETIN])
def test_a_bulletin_without_valid_currencies_fails(raw) -> None:
    # Found in a third review: an empty bulletin was stored as a successful run.
    with pytest.raises(ParseError, match="no valid currencies"):
        TcmbRates().parse(raw)
