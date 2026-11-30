"""Uložení indexů do SQLite."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .api import Instrument, PriceRow

SCHEMA = """
CREATE TABLE IF NOT EXISTS instruments (
    short_code       TEXT PRIMARY KEY,
    area             TEXT NOT NULL,
    product          TEXT NOT NULL,
    product_specific TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS index_prices (
    short_code       TEXT NOT NULL REFERENCES instruments(short_code),
    trade_date       TEXT NOT NULL,
    delivery_day     TEXT NOT NULL,
    settlement_price REAL,
    volume           REAL,
    currency         TEXT,
    unit             TEXT,
    fetched_at       TEXT NOT NULL,
    PRIMARY KEY (short_code, trade_date, delivery_day)
);

CREATE INDEX IF NOT EXISTS idx_index_prices_trade_date ON index_prices(trade_date);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def upsert_instruments(self, instruments: Iterable[Instrument]) -> None:
        now = _now()
        with self.conn:
            self.conn.executemany(
                """INSERT INTO instruments (short_code, area, product, product_specific, updated_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(short_code) DO UPDATE SET
                       area = excluded.area,
                       product = excluded.product,
                       product_specific = excluded.product_specific,
                       updated_at = excluded.updated_at""",
                [(i.short_code, i.area, i.product, i.product_specific, now) for i in instruments],
            )

    def last_trade_date(self, short_code: str) -> str | None:
        row = self.conn.execute(
            "SELECT MAX(trade_date) FROM index_prices WHERE short_code = ?", (short_code,)
        ).fetchone()
        return row[0] if row else None

    def upsert_prices(self, rows: Iterable[PriceRow]) -> int:
        """Zapíše řádky; vrací počet nových nebo změněných záznamů."""
        now = _now()
        before = self.conn.total_changes
        with self.conn:
            self.conn.executemany(
                """INSERT INTO index_prices
                       (short_code, trade_date, delivery_day, settlement_price, volume, currency, unit, fetched_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(short_code, trade_date, delivery_day) DO UPDATE SET
                       settlement_price = excluded.settlement_price,
                       volume = excluded.volume,
                       currency = excluded.currency,
                       unit = excluded.unit,
                       fetched_at = excluded.fetched_at
                   WHERE settlement_price IS NOT excluded.settlement_price
                      OR volume IS NOT excluded.volume""",
                [
                    (r.short_code, r.trade_date, r.delivery_day, r.settlement_price,
                     r.volume, r.currency, r.unit, now)
                    for r in rows
                ],
            )
        return self.conn.total_changes - before
