"""Inkrementální stažení indexů: od posledního zápisu v databázi po poslední dostupný záznam."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import date, timedelta

from .api import EexApiError, EexClient, FuturesSeries, Instrument
from .db import Database

# Plynové futures (produkt Physical) pro huby THE a CZ VTP, maturity Month/Quarter/Season/Year.
GAS_FUTURES_SERIES = [
    FuturesSeries("G0BM", "THE", "Physical", "Month"),
    FuturesSeries("G0BQ", "THE", "Physical", "Quarter"),
    FuturesSeries("G0BS", "THE", "Physical", "Season"),
    FuturesSeries("G0BY", "THE", "Physical", "Year"),
    FuturesSeries("G1BM", "CZVTP", "Physical", "Month"),
    FuturesSeries("G1BQ", "CZVTP", "Physical", "Quarter"),
    FuturesSeries("G1BS", "CZVTP", "Physical", "Season"),
    FuturesSeries("G1BY", "CZVTP", "Physical", "Year"),
]

log = logging.getLogger(__name__)

# Veřejné API vrací historii zhruba za posledních 12 měsíců.
DEFAULT_HISTORY_DAYS = 365
# Velikost jednoho dotazu (API vrací nejvýše ~365 řádků na dotaz).
CHUNK_DAYS = 120


@dataclass
class SyncResult:
    instruments: int = 0
    rows_written: int = 0
    failed: list[str] = field(default_factory=list)


@dataclass
class FuturesSyncResult:
    series: int = 0
    contracts: int = 0
    rows_written: int = 0
    failed: list[str] = field(default_factory=list)


def _windows(start: date, end: date, chunk_days: int = CHUNK_DAYS):
    cur = start
    while cur <= end:
        stop = min(cur + timedelta(days=chunk_days - 1), end)
        yield cur, stop
        cur = stop + timedelta(days=1)


def sync_instrument(
    client: EexClient,
    db: Database,
    instrument: Instrument,
    today: date,
    history_days: int = DEFAULT_HISTORY_DAYS,
) -> int:
    last = db.last_trade_date(instrument.short_code)
    if last:
        # Poslední den se stahuje znovu, aby se doplnily případné pozdější záznamy téhož dne.
        start = date.fromisoformat(last)
    else:
        start = today - timedelta(days=history_days)
    if start > today:
        return 0

    written = 0
    for win_start, win_end in _windows(start, today):
        rows = client.fetch_prices(instrument, win_start, win_end)
        written += db.upsert_prices(rows)
    log.info("%s: od %s, zapsáno %d", instrument.short_code, start, written)
    return written


def run_sync(
    client: EexClient,
    db: Database,
    product: str = "EGSI",
    today: date | None = None,
    history_days: int = DEFAULT_HISTORY_DAYS,
    pause: float = 0.3,
) -> SyncResult:
    today = today or date.today()
    instruments = client.list_instruments(product)
    if not instruments:
        raise EexApiError(f"Hub nevrátil žádné instrumenty pro produkt {product}")
    db.upsert_instruments(instruments)

    result = SyncResult(instruments=len(instruments))
    for inst in instruments:
        try:
            result.rows_written += sync_instrument(client, db, inst, today, history_days)
        except EexApiError as exc:
            log.error("%s: %s", inst.short_code, exc)
            result.failed.append(inst.short_code)
        if pause:
            time.sleep(pause)
    return result


def sync_futures_series(
    client: EexClient,
    db: Database,
    series: FuturesSeries,
    today: date,
    history_days: int = DEFAULT_HISTORY_DAYS,
    pause: float = 0.3,
) -> tuple[int, int]:
    """Stáhne EoD historii všech aktuálně kotovaných kontraktů jedné série.

    Vrací (počet kontraktů, počet zapsaných řádků).
    """
    contracts = client.list_futures_contracts(series, today)
    if not contracts:
        raise EexApiError(f"Série {series.short_code} nevrátila žádné kontrakty")
    db.upsert_futures_contracts(series, contracts)

    written = 0
    for contract in contracts:
        last = db.last_futures_trade_date(series.short_code, contract.maturity)
        start = date.fromisoformat(last) if last else today - timedelta(days=history_days)
        if start > today:
            continue
        # Futures endpoint vrací jen cca posledních 30 obchodních dní bez ohledu na rozsah,
        # takže stačí jediný dotaz; delší historie vzniká denním přičítáním.
        rows = client.fetch_futures_history(series, contract, start, today)
        written += db.upsert_futures_prices(rows)
        if pause:
            time.sleep(pause)
    log.info("%s (%s %s): %d kontraktů, zapsáno %d",
             series.short_code, series.area, series.maturity_type, len(contracts), written)
    return len(contracts), written


def run_futures_sync(
    client: EexClient,
    db: Database,
    series_list: list[FuturesSeries] | None = None,
    today: date | None = None,
    history_days: int = DEFAULT_HISTORY_DAYS,
    pause: float = 0.3,
) -> FuturesSyncResult:
    today = today or date.today()
    series_list = series_list if series_list is not None else GAS_FUTURES_SERIES
    result = FuturesSyncResult(series=len(series_list))
    for series in series_list:
        try:
            n_contracts, written = sync_futures_series(client, db, series, today, history_days, pause)
            result.contracts += n_contracts
            result.rows_written += written
        except EexApiError as exc:
            log.error("%s: %s", series.short_code, exc)
            result.failed.append(series.short_code)
        if pause:
            time.sleep(pause)
    return result
