"""The double-entry ledger.

Debits are positive and credits are negative, so a balanced entry sums to zero.

Accounts:
  HOUSE:BANK          cash the clearing house holds (an asset, normally positive)
  HOUSE:FEES          fees earned (income, normally negative)
  HOUSE:VARIATION     passes daily gains and losses between members; zero after each close
  MEMBER:<id>         what the house owes a member (a liability, normally negative)
"""

import sqlite3

BANK = "HOUSE:BANK"
FEES = "HOUSE:FEES"
VARIATION = "HOUSE:VARIATION"


class UnbalancedEntry(ValueError):
    pass


def member_account(member_id: str) -> str:
    return f"MEMBER:{member_id}"


def post(conn: sqlite3.Connection, date: str, kind: str, memo: str,
         lines: list[tuple[str, int]]) -> int:
    """Record one entry. Refuses anything that does not sum to zero."""
    if len(lines) < 2 or sum(amount for _, amount in lines) != 0:
        raise UnbalancedEntry(f"{kind} on {date} does not balance: {lines}")
    entry_id = conn.execute(
        "INSERT INTO entries (entry_date, kind, memo) VALUES (?, ?, ?)", (date, kind, memo)
    ).lastrowid
    conn.executemany(
        "INSERT INTO postings (entry_id, account, amount_cents) VALUES (?, ?, ?)",
        [(entry_id, account, amount) for account, amount in lines],
    )
    return entry_id


def balance(conn: sqlite3.Connection, account: str) -> int:
    """Debits minus credits."""
    return conn.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) FROM postings WHERE account = ?", (account,)
    ).fetchone()[0]


def collateral(conn: sqlite3.Connection, member_id: str) -> int:
    """What the house holds for a member. Negative means the member owes the house."""
    return -balance(conn, member_account(member_id))
