# EEX bot – plynové indexy a futures

Bot jednou denně stáhne z [EEX Market Data Hubu](https://www.eex.com/en/market-data/market-data-hub)
tyto plynové údaje a uloží je do SQLite:

- **Indexy EGSI** (European Gas Spot Index) – 48 instrumentů (12 hubů × Day / Weekend / Week / Month).
- **Futures na plyn (EoD)** pro huby **THE** a **CZ VTP** – produkt Physical, maturity
  Month / Quarter / Season / Year, se settlementem, objemem a open interest.

## Princip

Pro obě části platí stejná inkrementální logika: pro každý instrument (resp. kontrakt) zjistí
v databázi poslední `trade_date` a stáhne data od něj po poslední dostupný den. Zápis je upsert –
duplicity se nepřidají, opravené hodnoty EEX se přepíšou.

- **Indexy:** seznam instrumentů se bere z hubu (nové huby se přidají automaticky). Nový instrument
  se stáhne za posledních 365 dní.
- **Futures:** seznam kotovaných kontraktů se bere z posledního obchodního dne. Nové kontrakty se
  objeví automaticky, expirované zůstanou v databázi.

Hodnoty se čtou ze stejného API, které používá widget na eex.com (`api.eex-group.com/pub/market-data`).
Jde o neveřejné rozhraní bez dokumentace: odpovídá jen na požadavky s hlavičkami `Origin`/`Referer`
webu eex.com. Pokud ho EEX změní, bot skončí chybou a je nutné ho upravit. Spolehlivou alternativou
je placená služba EEX Group DataSource.

### Rozsah historie (omezení zdroje)

- **Indexy:** API vrací zhruba posledních 12 měsíců.
- **Futures:** API vrací jen cca **posledních 30 obchodních dní** na kontrakt. Hlubší historie
  zpětně zdarma není; delší řada vzniká tím, že bot běží denně a přičítá nové dny. Aby ve futures
  nevznikaly mezery, musí běžet alespoň jednou za ~30 dní.

## Databáze

Soubor `data/eex.sqlite`:

| tabulka             | obsah |
|---------------------|-------|
| `instruments`       | `short_code` (např. `EEX EGSI THE Day`), `area`, `product`, `product_specific` |
| `index_prices`      | `short_code`, `trade_date` (den zveřejnění), `delivery_day` (začátek dodávky), `settlement_price`, `volume`, `currency`, `unit`, `fetched_at` |
| `futures_contracts` | `short_code` (série, např. `G0BM`), `maturity` (`202612`), `area`, `product`, `maturity_type`, `label` (`Dec-26`) |
| `futures_prices`    | `short_code`, `maturity`, `trade_date` (EoD), `settlement_price`, `volume`, `open_interest` (loty), `open_interest_mwh`, `currency`, `unit`, `fetched_at` |

Primární klíče: `index_prices` = `(short_code, trade_date, delivery_day)`,
`futures_prices` = `(short_code, maturity, trade_date)`.

Série futures: THE = `G0BM`/`G0BQ`/`G0BS`/`G0BY`, CZ VTP = `G1BM`/`G1BQ`/`G1BS`/`G1BY`
(Month / Quarter / Season / Year).

Příklady dotazů:

```sql
-- denní index EGSI pro CZ VTP
SELECT trade_date, delivery_day, settlement_price
FROM index_prices
WHERE short_code = 'EEX EGSI CZ VTP Day'
ORDER BY delivery_day DESC LIMIT 10;

-- forwardová křivka THE k poslednímu dni
SELECT k.label, f.settlement_price, f.open_interest
FROM futures_prices f
JOIN futures_contracts k USING (short_code, maturity)
WHERE f.short_code = 'G0BM'
  AND f.trade_date = (SELECT MAX(trade_date) FROM futures_prices WHERE short_code = 'G0BM')
ORDER BY f.maturity;
```

## Spuštění

Potřebuje jen Python 3.10+ bez dalších balíčků.

```bash
python -m eex_bot                      # indexy i futures, databáze data/eex.sqlite
python -m eex_bot --db /cesta/eex.sqlite
python -m eex_bot --no-futures         # jen indexy EGSI
python -m eex_bot --no-indices         # jen plynové futures
python -m unittest discover -s tests -t .
```

Návratový kód je `1`, pokud se některý instrument nebo kontrakt nepodařilo stáhnout.

## Denní běh

- **GitHub Actions** – `.github/workflows/daily.yml` běží každý den v 05:23 UTC a změněnou databázi
  commitne do repozitáře. Ručně ho lze spustit přes *Actions → Denní stažení EGSI → Run workflow*.
- **Vlastní server (cron)**:

  ```cron
  23 6 * * * cd /opt/eex_bot && /usr/bin/python3 -m eex_bot >> /var/log/eex_bot.log 2>&1
  ```
