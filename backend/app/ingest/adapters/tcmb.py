"""TCMB (Central Bank of the Republic of Türkiye) indicative exchange rates.

One XML bulletin per business day, published around 15:30 Türkiye time: `today.xml` is the
latest bulletin, `YYYYMM/DDMMYYYY.xml` an archived one (404 on weekends and holidays).
Rates are TRY per `Unit` of the currency (JPY is quoted per 100). Some fields are empty for
some currencies (XDR has only ForexBuying).

XML from upstream is parsed with defusedxml: entity expansion and external entities are
refused (XXE, "billion laughs").
"""

from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import httpx
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.orm import Session

from app.ingest.base import ParseError, ParseResult, SourceAdapter, SourceInfo
from app.ingest.http import fetch_bytes
from app.ingest.upsert import upsert_changed
from app.models import FxRate

BASE_URL = "https://www.tcmb.gov.tr/kurlar"
TODAY_URL = f"{BASE_URL}/today.xml"
MAX_CURRENCIES = 100
MAX_RATE = Decimal("1000000")

UPDATABLE_COLUMNS = (
    "bulletin_no",
    "name_tr",
    "name_en",
    "unit",
    "forex_buying",
    "forex_selling",
    "banknote_buying",
    "banknote_selling",
)


def archive_url(day: date) -> str:
    return f"{BASE_URL}/{day:%Y%m}/{day:%d%m%Y}.xml"


@dataclass(frozen=True)
class FxRecord:
    source: str
    bulletin_date: date
    bulletin_no: str | None
    currency_code: str
    name_tr: str
    name_en: str
    unit: int
    forex_buying: Decimal | None
    forex_selling: Decimal | None
    banknote_buying: Decimal | None
    banknote_selling: Decimal | None


class TcmbCurrency(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    code: str = Field(pattern=r"^[A-Z]{3}$")
    name_tr: str = Field(min_length=1, max_length=64)
    name_en: str = Field(min_length=1, max_length=64)
    unit: int = Field(ge=1, le=100_000)
    forex_buying: Decimal | None = None
    forex_selling: Decimal | None = None
    banknote_buying: Decimal | None = None
    banknote_selling: Decimal | None = None

    @field_validator("forex_buying", "forex_selling", "banknote_buying", "banknote_selling")
    @classmethod
    def positive_and_bounded(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        if not value.is_finite() or value <= 0 or value >= MAX_RATE:
            raise ValueError("rate out of range")
        return value


def _decimal(text: str | None) -> Decimal | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        raise ValueError(f"not a number: {text!r}") from None


class TcmbRates(SourceAdapter[FxRecord]):
    info = SourceInfo(
        name="tcmb",
        title="TCMB indicative exchange rates",
        attribution="Türkiye Cumhuriyet Merkez Bankası (TCMB)",
        # One bulletin a day; polling every 30 minutes picks it up soon after 15:30.
        interval_seconds=1800,
        homepage="https://www.tcmb.gov.tr/kurlar/kurlar_tr.html",
        cache_namespace="fx",
        notes=[
            "Rates are TRY per unit of the currency; JPY is quoted per 100.",
            "No bulletin is published on weekends and public holidays.",
        ],
    )

    def fetch(self, client: httpx.Client, now: datetime) -> bytes:
        return fetch_bytes(client, TODAY_URL)

    def fetch_day(self, client: httpx.Client, day: date) -> bytes:
        """An archived bulletin; raises NotFoundError when none was published that day."""
        return fetch_bytes(client, archive_url(day))

    def parse(self, raw: bytes) -> ParseResult[FxRecord]:
        try:
            root = fromstring(raw)
        except DefusedXmlException as exc:
            raise ParseError(f"TCMB response uses forbidden XML features ({exc})") from exc
        except Exception as exc:  # ElementTree.ParseError and friends
            raise ParseError("TCMB response is not valid XML") from exc

        if root.tag != "Tarih_Date":
            raise ParseError(f"unexpected TCMB root element {root.tag!r}")
        try:
            bulletin_date = datetime.strptime(root.get("Tarih", ""), "%d.%m.%Y").date()
        except ValueError as exc:
            raise ParseError("TCMB bulletin has no valid date") from exc
        bulletin_no = (root.get("Bulten_No") or "").strip()[:16] or None

        currencies = root.findall("Currency")
        if len(currencies) > MAX_CURRENCIES:
            raise ParseError(f"TCMB bulletin lists more than {MAX_CURRENCIES} currencies")

        records: list[FxRecord] = []
        rejected = 0
        for element in currencies:
            try:
                currency = TcmbCurrency(
                    code=element.get("CurrencyCode", ""),
                    name_tr=element.findtext("Isim", ""),
                    name_en=element.findtext("CurrencyName", ""),
                    unit=element.findtext("Unit", ""),
                    forex_buying=_decimal(element.findtext("ForexBuying")),
                    forex_selling=_decimal(element.findtext("ForexSelling")),
                    banknote_buying=_decimal(element.findtext("BanknoteBuying")),
                    banknote_selling=_decimal(element.findtext("BanknoteSelling")),
                )
            except (ValidationError, ValueError):
                rejected += 1
                continue
            records.append(
                FxRecord(
                    source=self.info.name,
                    bulletin_date=bulletin_date,
                    bulletin_no=bulletin_no,
                    currency_code=currency.code,
                    name_tr=currency.name_tr,
                    name_en=currency.name_en,
                    unit=currency.unit,
                    forex_buying=currency.forex_buying,
                    forex_selling=currency.forex_selling,
                    banknote_buying=currency.banknote_buying,
                    banknote_selling=currency.banknote_selling,
                )
            )
        # A bulletin always lists the currencies TCMB publishes. None that validate means
        # the format changed; storing nothing and reporting success would hide it.
        if not records:
            raise ParseError(f"TCMB bulletin has no valid currencies ({rejected} rejected)")
        return ParseResult(records, rejected)

    def store(self, session: Session, records: list[FxRecord]) -> int:
        return upsert_changed(
            session,
            FxRate,
            (asdict(r) for r in records),
            key=("source", "bulletin_date", "currency_code"),
            constraint="uq_fx_rates_bulletin",
            columns=UPDATABLE_COLUMNS,
        )
