"""Read-only queries shared by the terminal report and the web page."""

from . import ledger


def member_summary(conn) -> list[dict]:
    """One row per member: collateral held, margin needed and total gain or loss."""
    rows = conn.execute("""
        SELECT m.member_id, m.defaulted_on,
               COALESCE((SELECT SUM(margin_cents + addon_cents) FROM positions p WHERE p.member_id = m.member_id
                         AND p.close_date = (SELECT MAX(close_date) FROM closed_days)), 0) AS margin,
               COALESCE((SELECT SUM(amount_cents) FROM margin_calls c
                         WHERE c.member_id = m.member_id AND c.status = 'paid'), 0) AS paid_in
        FROM members m ORDER BY m.member_id""").fetchall()
    result = []
    for row in rows:
        held = ledger.collateral(conn, row["member_id"])
        result.append({**dict(row), "collateral": held, "gain": held - row["paid_in"]})
    return result


def open_positions(conn, member_id: str) -> list:
    """A member's open positions at the last close."""
    return conn.execute("""
        SELECT p.symbol, p.quantity, r.price_cents, p.margin_cents, p.addon_cents,
               p.quantity * r.price_cents * i.multiplier AS value_cents
        FROM positions p
        JOIN prices r ON r.price_date = p.close_date AND r.symbol = p.symbol
        JOIN instruments i ON i.symbol = p.symbol
        WHERE p.member_id = ? AND p.close_date = (SELECT MAX(close_date) FROM closed_days)
        ORDER BY p.symbol""", (member_id,)).fetchall()


def statement(conn, member_id: str, limit: int = 50) -> list:
    """A member's latest ledger lines, newest first. Positive means money in."""
    return conn.execute("""
        SELECT e.entry_date, e.kind, e.memo, -p.amount_cents AS amount_cents
        FROM postings p JOIN entries e USING (entry_id)
        WHERE p.account = ? ORDER BY e.entry_id DESC LIMIT ?""",
        (ledger.member_account(member_id), limit)).fetchall()


def totals(conn) -> dict:
    return dict(conn.execute("""
        SELECT (SELECT COUNT(*) FROM closed_days) AS days,
               (SELECT MAX(close_date) FROM closed_days) AS last_day,
               (SELECT COUNT(*) FROM trades WHERE reject_reason IS NULL) AS accepted,
               (SELECT COUNT(*) FROM trades WHERE reject_reason IS NOT NULL) AS rejected,
               (SELECT COUNT(*) FROM entries) AS entries""").fetchone())
