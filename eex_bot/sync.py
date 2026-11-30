"""Inkrementální stažení indexů: od posledního zápisu v databázi po poslední dostupný záznam."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import date, timedelta

from .api import EexApiError, EexClient, Instrument
from .db import Database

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
