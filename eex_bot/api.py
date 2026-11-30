"""Klient pro veřejné API, ze kterého čte EEX Market Data Hub (www.eex.com)."""

from __future__ import annotations

import base64
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, timedelta

log = logging.getLogger(__name__)

MARKET_DATA_URL = "https://api.eex-group.com/pub/market-data"
FILTER_URL = "https://api.eex-group.com/pub/customise-widget/filter-data-with-scope"

# API odpovídá jen na požadavky, které vypadají jako z widgetu na eex.com.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
    ),
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Origin": "https://www.eex.com",
    "Referer": "https://www.eex.com/",
}


@dataclass(frozen=True)
class Instrument:
    short_code: str  # např. "EEX EGSI THE Day"
    area: str  # např. "THE"
    product: str  # "EGSI"
    product_specific: str  # Day / Weekend / Week / Month


@dataclass(frozen=True)
class FuturesSeries:
    short_code: str  # kód série, např. "G0BM"
    area: str  # "THE" / "CZVTP"
    product: str  # "Physical"
    maturity_type: str  # Month / Quarter / Season / Year


@dataclass(frozen=True)
class FuturesContract:
    short_code: str
    maturity: str  # konkrétní kontrakt, např. "202612"
    label: str  # čitelný popis, např. "Dec-26", "Q1-27", "CAL-27"


@dataclass(frozen=True)
class FuturesRow:
    short_code: str
    maturity: str
    trade_date: str  # ISO datum obchodování (EoD)
    settlement_price: float | None
    volume: float | None  # obchodovaný objem
    open_interest: float | None  # gross open interest (loty)
    open_interest_mwh: float | None  # gross open interest (MWh)
    currency: str | None
    unit: str | None


@dataclass(frozen=True)
class PriceRow:
    short_code: str
    trade_date: str  # ISO datum zveřejnění indexu
    delivery_day: str  # ISO datum začátku dodávky
    settlement_price: float | None
    volume: float | None
    currency: str | None
    unit: str | None


class EexApiError(RuntimeError):
    pass


class EexClient:
    def __init__(self, timeout: float = 60.0, retries: int = 4, backoff: float = 2.0):
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff

    def _request(self, url: str, data: bytes | None = None) -> dict:
        last_exc: Exception | None = None
        for attempt in range(1, self.retries + 1):
            req = urllib.request.Request(url, data=data, headers=HEADERS)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                # 4xx kromě 429 nemá smysl opakovat
                if 400 <= exc.code < 500 and exc.code != 429:
                    body = exc.read().decode("utf-8", "replace")[:300]
                    raise EexApiError(f"HTTP {exc.code} pro {url}: {body}") from exc
                last_exc = exc
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last_exc = exc
            wait = self.backoff ** attempt
            log.warning("Pokus %d/%d selhal (%s), další za %.0f s", attempt, self.retries, last_exc, wait)
            time.sleep(wait)
        raise EexApiError(f"Požadavek se nezdařil: {url}: {last_exc}")

    def list_instruments(self, product: str = "EGSI") -> list[Instrument]:
        """Vrátí všechny plynové indexy daného produktu, které hub nabízí."""
        scope = [{
            "commodity": "All", "pricing": "All", "area": "All",
            "product": "All", "productSpecific": "All", "maturityType": "All",
        }]
        encoded = base64.b64encode(json.dumps(scope, separators=(",", ":")).encode()).decode()
        url = FILTER_URL + "?" + urllib.parse.urlencode({"data": encoded})
        obj = self._request(url, data=urllib.parse.urlencode({"data": encoded}).encode())
        header = obj["header"]
        result: dict[str, Instrument] = {}
        for raw in obj["data"]:
            row = dict(zip(header, raw))
            if row.get("commodity") != "NATGAS" or row.get("pricing") != "I":
                continue
            if row.get("product") != product:
                continue
            result[row["shortCode"]] = Instrument(
                short_code=row["shortCode"],
                area=row["area"],
                product=row["product"],
                product_specific=row["productSpecific"],
            )
        return sorted(result.values(), key=lambda i: i.short_code)

    def fetch_prices(self, instrument: Instrument, start: date, end: date) -> list[PriceRow]:
        """Stáhne hodnoty indexu se dnem obchodování v intervalu <start, end>."""
        params = {
            "shortCode": instrument.short_code,
            "commodity": "NATGAS",
            "pricing": "I",
            "area": instrument.area,
            "product": instrument.product,
            "maturity": "undefined",
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "maturityType": "undefined",
            "isRolling": "true",
        }
        url = MARKET_DATA_URL + "/table-data?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
        obj = self._request(url)
        return parse_table_data(obj)

    def _contracts_on_day(self, series: FuturesSeries, on_day: date) -> list[FuturesContract]:
        params = {
            "commodity": "NATGAS",
            "pricing": "F",
            "area": series.area,
            "product": series.product,
            "startDate": on_day.isoformat(),
            "endDate": on_day.isoformat(),
            "shortCode": series.short_code,
        }
        url = MARKET_DATA_URL + "/table-data-contract-view?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
        obj = self._request(url)
        header = obj.get("header") or []
        out: dict[str, FuturesContract] = {}
        for raw in obj.get("data") or []:
            r = dict(zip(header, raw))
            mat = r.get("maturity")
            if mat is None:
                continue
            out[str(mat)] = FuturesContract(series.short_code, str(mat), r.get("contract") or str(mat))
        return sorted(out.values(), key=lambda c: c.maturity)

    def list_futures_contracts(self, series: FuturesSeries, on_day: date, lookback: int = 7) -> list[FuturesContract]:
        """Vrátí kotované kontrakty série; o víkendech/svátcích hledá poslední obchodní den."""
        for back in range(lookback + 1):
            contracts = self._contracts_on_day(series, on_day - timedelta(days=back))
            if contracts:
                return contracts
        return []

    def fetch_futures_history(
        self, series: FuturesSeries, contract: FuturesContract, start: date, end: date
    ) -> list[FuturesRow]:
        """Stáhne EoD historii jednoho kontraktu (maturity) v intervalu <start, end>."""
        params = {
            "shortCode": series.short_code,
            "commodity": "NATGAS",
            "pricing": "F",
            "area": series.area,
            "product": series.product,
            "maturity": contract.maturity,
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "maturityType": series.maturity_type,
            "isRolling": "false",
        }
        url = MARKET_DATA_URL + "/table-data?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
        obj = self._request(url)
        return parse_futures_table(obj)


def parse_futures_table(obj: dict) -> list[FuturesRow]:
    header = obj.get("header") or []
    currency = obj.get("currency")
    unit = obj.get("uOM")
    rows = []
    for raw in obj.get("data") or []:
        r = dict(zip(header, raw))
        if not r.get("tradeDate") or r.get("maturityDate") is None:
            continue
        rows.append(FuturesRow(
            short_code=r["shortCode"],
            maturity=str(r["maturityDate"]),
            trade_date=r["tradeDate"],
            settlement_price=r.get("settlPx"),
            volume=r.get("totVolTrdd"),
            open_interest=r.get("grossOpenInt"),
            open_interest_mwh=r.get("grossOpenIntSz"),
            currency=currency,
            unit=unit,
        ))
    return rows


def parse_table_data(obj: dict) -> list[PriceRow]:
    header = obj.get("header") or []
    currency = obj.get("currency")
    unit = obj.get("uOM")
    rows = []
    for raw in obj.get("data") or []:
        r = dict(zip(header, raw))
        if not r.get("tradeDate") or not r.get("deliveryDay"):
            continue
        rows.append(PriceRow(
            short_code=r["shortCode"],
            trade_date=r["tradeDate"],
            delivery_day=r["deliveryDay"],
            settlement_price=r.get("settlPx"),
            volume=r.get("totVolTrdd"),
            currency=currency,
            unit=unit,
        ))
    return rows
