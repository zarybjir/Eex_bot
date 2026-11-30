# EEX bot – indexy EGSI

Bot jednou denně stáhne hodnoty plynových indexů **EGSI** (European Gas Spot Index) ze stránky
[EEX Market Data Hub](https://www.eex.com/en/market-data/market-data-hub) a uloží je do SQLite.

## Princip

1. Z hubu načte seznam všech instrumentů EGSI (aktuálně 48: 12 hubů × Day / Weekend / Week / Month).
   Nové huby se do seznamu přidají automaticky.
2. Pro každý instrument zjistí v databázi poslední `trade_date`.
3. Stáhne data od tohoto dne (včetně) po poslední dostupný záznam a zapíše je pomocí upsertu.
   Duplicitní řádky se nezapisují a opravené hodnoty se přepíšou.
4. Instrument bez záznamu v databázi se stáhne za posledních 365 dní (`--history-days`).

Hodnoty se čtou ze stejného API, které používá widget na eex.com (`api.eex-group.com/pub/market-data`).
Jde o neveřejné rozhraní bez dokumentace: odpovídá jen na požadavky s hlavičkami `Origin`/`Referer`
webu eex.com a historii poskytuje zhruba za posledních 12 měsíců. Pokud ho EEX změní, bot skončí
chybou a je nutné ho upravit. Spolehlivou alternativou je placená služba EEX Group DataSource.

## Databáze

Soubor `data/eex.sqlite`:

| tabulka        | obsah |
|----------------|-------|
| `instruments`  | `short_code` (např. `EEX EGSI THE Day`), `area`, `product`, `product_specific` |
| `index_prices` | `short_code`, `trade_date` (den zveřejnění), `delivery_day` (začátek dodávky), `settlement_price`, `volume`, `currency`, `unit`, `fetched_at` |

Primární klíč `index_prices` je `(short_code, trade_date, delivery_day)`.

Příklad dotazu:

```sql
SELECT trade_date, delivery_day, settlement_price
FROM index_prices
WHERE short_code = 'EEX EGSI CZ VTP Day'
ORDER BY delivery_day DESC
LIMIT 10;
```

## Spuštění

Potřebuje jen Python 3.10+ bez dalších balíčků.

```bash
python -m eex_bot                      # výchozí databáze data/eex.sqlite
python -m eex_bot --db /cesta/eex.sqlite
python -m unittest discover -s tests -t .
```

Návratový kód je `1`, pokud se některý instrument nepodařilo stáhnout.

## Denní běh

- **GitHub Actions** – `.github/workflows/daily.yml` běží každý den v 05:23 UTC a změněnou databázi
  commitne do repozitáře. Ručně ho lze spustit přes *Actions → Denní stažení EGSI → Run workflow*.
- **Vlastní server (cron)**:

  ```cron
  23 6 * * * cd /opt/eex_bot && /usr/bin/python3 -m eex_bot >> /var/log/eex_bot.log 2>&1
  ```
