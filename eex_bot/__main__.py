"""Spuštění: python -m eex_bot [--db data/eex.sqlite]"""

from __future__ import annotations

import argparse
import logging
import os
import sys

from .api import EexClient
from .db import Database
from .sync import DEFAULT_HISTORY_DAYS, run_futures_sync, run_sync


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stažení indexů EGSI z EEX Market Data Hubu do SQLite.")
    parser.add_argument("--db", default=os.environ.get("EEX_DB_PATH", "data/eex.sqlite"),
                        help="cesta k SQLite databázi (výchozí: data/eex.sqlite nebo EEX_DB_PATH)")
    parser.add_argument("--product", default="EGSI", help="produkt indexu (výchozí: EGSI)")
    parser.add_argument("--history-days", type=int, default=DEFAULT_HISTORY_DAYS,
                        help="kolik dní zpět stáhnout pro nový instrument/kontrakt bez záznamu v databázi")
    parser.add_argument("--no-indices", action="store_true", help="přeskočit indexy EGSI")
    parser.add_argument("--no-futures", action="store_true", help="přeskočit plynové futures")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    client = EexClient()
    failed: list[str] = []
    with Database(args.db) as db:
        if not args.no_indices:
            r = run_sync(client, db, product=args.product, history_days=args.history_days)
            logging.info("Indexy %s: %d instrumentů, %d zapsaných řádků, %d chyb",
                         args.product, r.instruments, r.rows_written, len(r.failed))
            failed += r.failed
        if not args.no_futures:
            f = run_futures_sync(client, db, history_days=args.history_days)
            logging.info("Futures (plyn): %d sérií, %d kontraktů, %d zapsaných řádků, %d chyb",
                         f.series, f.contracts, f.rows_written, len(f.failed))
            failed += f.failed

    if failed:
        logging.error("Nestaženo: %s", ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
