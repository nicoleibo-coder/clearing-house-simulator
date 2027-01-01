import sqlite3

import pytest

from clearinghouse import ledger
from clearinghouse.money import percent_round_up, show


def test_entry_must_balance(conn):
    with pytest.raises(ledger.UnbalancedEntry):
        ledger.post(conn, "2030-01-01", "test", "", [("A", 100), ("B", -99)])
    assert conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0] == 0


def test_balance_and_member_sign(conn):
    ledger.post(conn, "2030-01-01", "test", "", [(ledger.BANK, 500), ("MEMBER:ANA", -500)])
    assert ledger.balance(conn, ledger.BANK) == 500
    assert ledger.collateral(conn, "ANA") == 500


@pytest.mark.parametrize("sql", [
    "UPDATE postings SET amount_cents = 1", "DELETE FROM postings",
    "UPDATE entries SET memo = 'x'", "DELETE FROM entries",
])
def test_ledger_is_append_only(conn, sql):
    ledger.post(conn, "2030-01-01", "test", "", [("A", 100), ("B", -100)])
    with pytest.raises(sqlite3.IntegrityError, match="cannot be"):
        conn.execute(sql)


def test_margin_rounds_up_to_the_next_cent():
    assert percent_round_up(10_000, 250) == 250
    assert percent_round_up(10_001, 250) == 251


def test_show():
    assert show(-123456) == "-1,234.56"
    assert show(5) == "0.05"
