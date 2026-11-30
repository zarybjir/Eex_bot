import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from eex_bot.api import Instrument, PriceRow, parse_table_data
from eex_bot.db import Database
from eex_bot.sync import run_sync

THE_DAY = Instrument("EEX EGSI THE Day", "THE", "EGSI", "Day")
TTF_MONTH = Instrument("EEX EGSI TTF Month", "TTF", "EGSI", "Month")


class FakeClient:
    """Simuluje API: pro každý instrument drží řadu (trade_date -> cena)."""

    def __init__(self, series: dict[str, dict[date, float]]):
        self.series = series
        self.calls: list[tuple[str, date, date]] = []

    def list_instruments(self, product="EGSI"):
        return [THE_DAY, TTF_MONTH]

    def fetch_prices(self, inst, start, end):
        self.calls.append((inst.short_code, start, end))
        return [
            PriceRow(inst.short_code, d.isoformat(), (d + timedelta(days=1)).isoformat(), p, None, "EUR", "MWh")
            for d, p in sorted(self.series.get(inst.short_code, {}).items())
            if start <= d <= end
        ]


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "t.sqlite")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_initial_then_incremental(self):
        today = date(2026, 11, 30)
        series = {THE_DAY.short_code: {today - timedelta(days=i): 80.0 + i for i in range(1, 400)}}
        client = FakeClient(series)

        first = run_sync(client, self.db, today=today, history_days=365, pause=0)
        self.assertEqual(first.instruments, 2)
        self.assertEqual(first.rows_written, 365)  # jen poslední rok
        self.assertEqual(self.db.last_trade_date(THE_DAY.short_code), "2026-11-29")
        self.assertIsNone(self.db.last_trade_date(TTF_MONTH.short_code))

        # Další den: nový záznam + opakovaný běh nezapíše duplicity
        series[THE_DAY.short_code][today] = 99.0
        client.calls.clear()
        second = run_sync(client, self.db, today=today + timedelta(days=1), history_days=365, pause=0)
        self.assertEqual(second.rows_written, 1)
        start_of_the = [c for c in client.calls if c[0] == THE_DAY.short_code][0][1]
        self.assertEqual(start_of_the, date(2026, 11, 29))  # od posledního zápisu

        third = run_sync(client, self.db, today=today + timedelta(days=1), history_days=365, pause=0)
        self.assertEqual(third.rows_written, 0)

    def test_revised_price_is_updated(self):
        today = date(2026, 11, 30)
        series = {THE_DAY.short_code: {date(2026, 11, 27): 85.0}}
        client = FakeClient(series)
        run_sync(client, self.db, today=today, pause=0)
        series[THE_DAY.short_code][date(2026, 11, 27)] = 85.5
        self.assertEqual(run_sync(client, self.db, today=today, pause=0).rows_written, 1)
        price = self.db.conn.execute("SELECT settlement_price FROM index_prices").fetchone()[0]
        self.assertEqual(price, 85.5)


class ParseTest(unittest.TestCase):
    def test_parse_table_data(self):
        obj = {
            "header": ["shortCode", "maturityDate", "tradeDate", "totVolTrdd", "settlPx", "deliveryDay"],
            "data": [["EEX EGSI CZ VTP Day", None, "2026-11-27", None, 85.277, "2026-11-30"]],
            "uOM": "MWh",
            "currency": "EUR",
        }
        rows = parse_table_data(obj)
        self.assertEqual(rows, [PriceRow("EEX EGSI CZ VTP Day", "2026-11-27", "2026-11-30", 85.277, None, "EUR", "MWh")])


if __name__ == "__main__":
    unittest.main()
