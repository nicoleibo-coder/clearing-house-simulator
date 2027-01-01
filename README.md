# Clearing house simulator

When two firms trade futures, neither wants to depend on the other still being solvent next
month. A clearing house solves that by becoming the buyer to every seller and the seller to
every buyer. In exchange it takes on a hard job: it must know, every day and to the cent, who
owes what, and it must hold enough collateral to survive a member going bust.

This project simulates that job. It accepts trades, settles gains and losses daily, calls
margin, and records every cash movement in a double-entry ledger. All members, trades and
prices are made up.

## Why corrections and defaults are hard

A normal day is easy. Two things make it difficult, and they get worse together.

**Late corrections.** Suppose a trade from six weeks ago was booked at the wrong price. Fixing
it changes that day's gains, which changes the collateral each side held, which may change a
margin call, and every day since was built on the result. The books cannot simply be
rewritten, because members have already paid and received cash on the old figures. The correction
has to leave the old statements as they were issued and still bring today's balances to exactly
where they should be.

**Defaults.** When a member cannot pay, the house is left holding its positions and has to sell
them. If a position is larger than the market normally trades in a day, there may be no buyers
near the last price, and selling pushes the price down further. The loss then has to be shared
out in a fixed order, to the cent.

**Both at once.** A correction can show that a member should have defaulted earlier, or should
not have defaulted at all.

## What works today

At the close of each day the simulator nets trades into positions, moves gains and losses
between members, charges fees and calls margin. A member that cannot pay is marked as defaulted
and can no longer trade.

Margin has two parts:

- **A flat rate** on the value of the position, from 2.5% for the bond future to 12% for crude.
- **An illiquidity add-on.** Contracts above 20% of average daily volume over the last five days
  carry double margin. A thinly traded contract reaches that limit quickly. The sample market
  includes one, `CORP`, which gets about 2% of the trades.

The results are checked against a separate calculation that starts again from the raw trades.

What it cannot do yet:

- **Corrections are refused.** Once a day is closed, nothing dated that day can change.
- **Defaults are recorded, not resolved.** The positions stay open and nobody covers the loss.
- **Recovery is per day.** A crash during a close discards that close and runs it again. Margin
  is not calculated during the day.
- **The reference has gaps.** It recomputes balances, and the last day's margin, but takes the
  recorded margin payments and defaults as given.
- **Excess collateral is not paid back**, and portfolios have no cost basis.

## The target

> After 1 million simulated trades over 250 days, with 1,000 late corrections arriving one at a
> time and at least 3 member defaults, every position, balance and margin call matches an
> independent reference model to the cent. 99% of corrections are applied and saved in under
> 100 milliseconds. Killing the process at any moment loses nothing.

None of this is met yet, because corrections are not supported. For scale: on a 4-core Linux
machine, running the daily closes for the same 1 million trades takes about 3 seconds, with
another 7 to accept the trades. Re-running closes after each correction would therefore miss the
target by a wide margin for anything but the most recent days. `python scripts/benchmark.py`
repeats the measurement.

## Milestones

| | Milestone | Done when |
| --- | --- | --- |
| 1 | Reference model that also recomputes margin calls and defaults | 1,000 random markets agree on every figure, and 10 deliberately planted bugs are all caught |
| 2 | Late trades and corrections, booked as new ledger entries | 1,000 random correction sequences match the reference, and every old statement reprints unchanged |
| 3 | Default management: sell the positions at a price that reflects their size, then share the loss in order | Each layer of losses matches a case worked by hand, and 1,000 random defaults add up to the cent |
| 4 | Margin during the day, with recovery from a crash at any point | 1,000 kills at random moments all recover to identical books |
| 5 | Speed | The target above is met, then repeated with 10 million trades |
| 6 | Portfolio ledger with tax lots, realised gains and client accounts | Every portfolio agrees with the clearing house every day, corrections included |

## Run it

Python 3.12 or later. There is nothing to install.

```bash
python3 -m clearinghouse simulate --seed 1 --shock-day 10   # 20 days, prices drop 40% on day 10
python3 -m clearinghouse report                             # members' balances
python3 -m clearinghouse verify                             # check the books
python3 -m clearinghouse web                                # http://127.0.0.1:8000
```

Results are saved in `run.db`. If a run stops, the same command carries on from the last closed
day. Delete `run.db` before changing the settings.

## Run the tests

```bash
pip install pytest ruff
pytest
ruff check .
```

The tests cover cases worked out by hand, random markets compared with the reference, and a run
that is killed three times and must finish with the same books as one that was not. They need no
network connection.

## Code

| File | Purpose |
| --- | --- |
| `clearinghouse/clearing.py` | Accepts trades and closes each day. Start here. |
| `clearinghouse/ledger.py` | Posts balanced entries and reads balances. |
| `clearinghouse/schema.sql` | The tables. The ledger tables refuse updates and deletes. |
| `clearinghouse/checks.py` | The independent reference and the other checks. |
| `clearinghouse/simulator.py` | Generates members, prices and trades from a seed. |
| `clearinghouse/reports.py`, `web.py`, `cli.py` | Show the results. |

Amounts are whole cents, never floats, and margin rounds up. Each daily close is a single
database transaction, so a day is either fully closed or not closed at all.
