"""Spuštění: python -m eex_bot [--db data/eex.sqlite]"""

from __future__ import annotations

import argparse
import logging
import os
import sys

from .api import EexClient
from .db import Database
from .sync import DEFAULT_HISTORY_DAYS, run_sync


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stažení indexů EGSI z EEX Market Data Hubu do SQLite.")
    parser.add_argument("--db", default=os.environ.get("EEX_DB_PATH", "data/eex.sqlite"),
                        help="cesta k SQLite databázi (výchozí: data/eex.sqlite nebo EEX_DB_PATH)")
    parser.add_argument("--product", default="EGSI", help="produkt indexu (výchozí: EGSI)")
    parser.add_argument("--history-days", type=int, default=DEFAULT_HISTORY_DAYS,
                        help="kolik dní zpět stáhnout pro instrument bez záznamu v databázi")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    with Database(args.db) as db:
        result = run_sync(EexClient(), db, product=args.product, history_days=args.history_days)

    logging.info("Hotovo: %d instrumentů, %d zapsaných řádků, %d chyb",
                 result.instruments, result.rows_written, len(result.failed))
    if result.failed:
        logging.error("Nestaženo: %s", ", ".join(result.failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
