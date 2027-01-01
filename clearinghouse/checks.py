"""Independent checks of a finished run.

`reference_collateral` is the slow, obvious answer. It never reads the ledger or the saved
positions. It goes back to the raw trades and the last price, because the daily gains on a
contract always add up to (last price - trade price). If the day-by-day engine and this
shortcut disagree by one cent, the engine is wrong.
"""

from . import ledger


def reference_collateral(conn) -> dict[str, int]:
    terms = {r["symbol"]: r for r in conn.execute("SELECT * FROM instruments")}
    last_prices = {r["symbol"]: r["price_cents"] for r in conn.execute(
        "SELECT symbol, price_cents FROM prices "
        "WHERE price_date = (SELECT MAX(close_date) FROM closed_days)")}
    result = {r["member_id"]: 0 for r in conn.execute("SELECT member_id FROM members")}
    for call in conn.execute("SELECT * FROM margin_calls WHERE status = 'paid'"):
        result[call["member_id"]] += call["amount_cents"]
    for trade in conn.execute(
            "SELECT * FROM trades WHERE reject_reason IS NULL "
            "AND trade_date <= (SELECT MAX(close_date) FROM closed_days)"):
        term = terms[trade["symbol"]]
        move = last_prices[trade["symbol"]] - trade["price_cents"]
        gain = move * trade["quantity"] * term["multiplier"]
        fee = trade["quantity"] * term["fee_cents"]
        result[trade["buyer"]] += gain - fee
        result[trade["seller"]] += -gain - fee
    return result


def run_checks(conn) -> list[tuple[str, bool, str]]:
    """Return (name, passed, detail) for each check."""
    def one(sql):
        return conn.execute(sql).fetchone()[0]

    unbalanced = one("SELECT COUNT(*) FROM (SELECT entry_id FROM postings "
                     "GROUP BY entry_id HAVING SUM(amount_cents) <> 0)")
    total = one("SELECT COALESCE(SUM(amount_cents), 0) FROM postings")
    variation = ledger.balance(conn, ledger.VARIATION)
    lopsided = one("SELECT COUNT(*) FROM (SELECT 1 FROM positions "
                   "GROUP BY close_date, symbol HAVING SUM(quantity) <> 0)")
    expected = reference_collateral(conn)
    wrong = [m for m, cents in expected.items() if ledger.collateral(conn, m) != cents]
    return [
        ("Every ledger entry balances", unbalanced == 0, f"{unbalanced} unbalanced"),
        ("The whole ledger sums to zero", total == 0, f"off by {total} cents"),
        ("Gains and losses cancel out", variation == 0, f"{variation} cents left over"),
        ("Longs equal shorts every day", lopsided == 0, f"{lopsided} mismatches"),
        ("Balances match the reference", not wrong,
         f"{len(wrong)} of {len(expected)} members differ"),
    ]
