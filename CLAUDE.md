# Working on this repository

- Run `pytest` and `ruff check .` before calling a change finished.
- Amounts are integer cents. Never use floats for money.
- Write to the ledger only through `ledger.post`. Entries are never edited or deleted; fix a
  mistake with a new entry.
- A change to how money moves needs a small test worked out by hand, as in
  `tests/test_clearing.py`, as well as the random runs against the reference.
- Keep `checks.py` independent: it must not reuse code or saved results from `clearing.py`
  beyond the paid margin calls it lists as input.
- The same seed must always give the same books, row for row.
- All data is simulated. Never add real market, member or personal data.
- Update "What it cannot do yet" in the README when a limit is removed.
