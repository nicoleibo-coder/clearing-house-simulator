# Clearing house simulator

When two firms trade futures, neither wants to depend on the other still being solvent next
month. A clearing house, or central counterparty, solves that by becoming the buyer to every
seller and the seller to every buyer. It must then know, every day and to the cent, who owes
what, and hold enough collateral to survive a member going bust.

The goal of this project is an engine for the moment those books turn out to be wrong. Given a
late correction to an old trade, it should find which members and days the correction touches,
recompute only those, and book the difference without editing history.

**Status:** the daily clearing cycle that the engine will work on is built and tested. The
correction engine and the default cascade are not built yet.

## The problem

**Late corrections.** Suppose a trade from six weeks ago was booked at the wrong price. Fixing
it changes that day's gains, which changes the collateral each side held, which may change a
margin call, and every day since was built on the result. The books cannot simply be
rewritten, because members have already paid and received cash on the old figures. The
correction has to leave the old statements as they were issued and still bring today's balances
to exactly where they should be.

**Retroactive defaults.** A correction can show that a member should have defaulted earlier, or
never should have. Everything that followed from that default is then in question too.

**The default cascade.** When a member defaults, the house has to sell its positions. If they
are larger than the market normally trades in a day, selling moves the price. The new price
means losses and margin calls for everyone else holding the same contract, and the next member
may fail as well. At each step the loss is shared out in a fixed order, called the waterfall:
the failed member's collateral, its default fund contribution, the house's own capital, then the
other members' contributions.

## What works today

At the close of each day the simulator nets trades into positions, moves gains and losses
between members, charges fees and calls margin. Every cash movement is posted to an append-only
double-entry ledger. A member that cannot pay a margin call is marked as defaulted and can no
longer trade.

Margin has two parts:

- **A flat rate** on the value of the position, from 2.5% for the bond future to 12% for crude.
- **An illiquidity add-on.** Contracts above 20% of average daily volume over the last five days
  carry double margin. A thinly traded contract reaches that limit quickly. The sample market
  includes one, `CORP`, which gets about 2% of the trades.

The results are checked against a separate calculation that starts again from the raw trades.
All members, trades and prices are made up. A run has 8 members by default (`--members` changes
that) and 5 instruments.

## What it cannot do yet

- **Corrections are refused.** Once a day is closed, nothing dated that day can change.
- **Defaults are recorded, not resolved.** Positions stay open, there is no liquidation or
  cascade, and nobody covers the loss. There is no default fund.
- **Recovery is per day.** A crash during a close discards that close and runs it again. Margin
  is not calculated during the day.
- **The reference has gaps.** It recomputes balances, and the last day's margin, but takes the
  recorded margin payments and defaults as given.
- **The market is small.** The instrument list is fixed at 5, against a target of about 20.
- **Excess collateral is not paid back** to members.

## The target

About 40 members and 20 instruments, some of them thinly traded.

> After 1 million simulated trades over 250 days, with 1,000 late corrections arriving one at a
> time and at least 3 member defaults, every position, cash balance and margin call matches an
> independent reference model to the cent. 99% of corrections are applied and saved in under
> 100 milliseconds. Killing the process at any moment loses nothing.

None of this is met yet, because corrections are not supported. For scale: with 40 members and
today's 5 instruments, the daily closes for 1 million trades take about 8 seconds on a 4-core
Linux machine, or roughly 30 milliseconds a day. Running them again after each correction would
pass the 100 millisecond limit after only a few days of history. The engine has to do less work
than that. `python scripts/benchmark.py 250 4000 40` repeats the measurement.

## Plan

| | Stage | Done when |
| --- | --- | --- |
| 1 | Reference model that also recomputes margin calls and defaults | It agrees with the daily close on random markets, and 10 deliberately planted bugs are all caught |
| 2 | Correction engine: adjusting entries, and recomputing only the members and days affected | 1,000 random correction sequences match the reference, and every issued statement reprints unchanged |
| 3 | Default management: liquidation priced by size against liquidity, the waterfall and the cascade | Each layer of losses matches a case worked by hand, and a cascade of at least 3 defaults matches the reference |
| 4 | Margin during the day, with recovery from a crash at any point | 1,000 kills at random moments all recover to identical books |
| 5 | Performance | The full target is met, then repeated with 10 million trades |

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
