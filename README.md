# Clearing house simulator

A clearing house stands between the buyer and the seller of every trade, so neither has to
trust the other. This project simulates one for futures-style contracts, and keeps its books
in a double-entry ledger. Every member, trade and price is made up.

At the end of each trading day it:

1. nets each member's trades into one position per instrument,
2. moves the day's gains and losses between members (variation margin),
3. charges fees,
4. compares each member's collateral with its initial margin, and calls for more if it is short,
5. marks a member as defaulted if it cannot pay.

## Run it

It needs Python 3.12 or later and nothing else.

```bash
python3 -m clearinghouse simulate --seed 2 --shock-day 10   # 20 days, with a crash on day 10
python3 -m clearinghouse report                             # members' balances
python3 -m clearinghouse verify                             # check the books
python3 -m clearinghouse web                                # http://127.0.0.1:8000
```

The results go into `run.db`, a SQLite file. Stop a simulation at any point and run the same
command again: it carries on from the last closed day. Delete `run.db` before you change the
settings.

## Test it

```bash
pip install -e ".[dev]"
pytest
ruff check .
```

## How it fits together

| File | What it does |
| --- | --- |
| `clearinghouse/schema.sql` | The tables. The ledger tables refuse updates and deletes. |
| `clearinghouse/ledger.py` | Posts balanced entries and reads balances. |
| `clearinghouse/clearing.py` | Accepts trades and closes each day. |
| `clearinghouse/checks.py` | Checks the books against a separate calculation. |
| `clearinghouse/simulator.py` | Makes up members, prices and trades from a seed. |
| `clearinghouse/reports.py`, `web.py`, `cli.py` | Show the results. |

Amounts are whole cents and never floats. Margin is the only amount that needs rounding, and it
rounds up. Each close is one database transaction, so a crash leaves the day either fully closed
or fully open.

`checks.py` does not trust the daily engine. It works out each balance from the raw trades and
the last price, then compares to the cent.

## Known limits

- **Late trades and corrections are refused.** Once a day is closed, nothing dated that day can
  be added, changed or cancelled.
- **Defaults are recorded but not resolved.** A defaulted member cannot trade, but its positions
  stay open and nobody covers its losses.
- **Recovery is per day.** A crash during a close throws away that close and redoes it. Margin is
  never calculated during the day.
- **The check covers less than the engine.** It does not recompute margin calls or defaults
  independently; it takes the recorded paid calls as given.
- **Excess collateral is never paid back** to members.
- **Portfolios have no cost basis**, so realised and unrealised gains are not separated.
