"""The clearing house: accept trades, then close each day.

The house stands between buyer and seller of every trade. At the close it
  1. nets each member's trades into one position per instrument,
  2. moves the day's gains and losses between members (variation margin),
  3. charges fees,
  4. checks that each member's collateral covers its margin, including extra margin on
     positions too big to sell quickly, and calls for more.
A member that cannot pay a call is marked as defaulted.
"""

import sqlite3
from dataclasses import dataclass

from . import ledger
from .db import transaction
from .money import BPS, percent_round_up

VOLUME_DAYS = 5  # average daily volume looks back this many closed days, today included


class ClearingError(Exception):
    pass


@dataclass(frozen=True)
class Trade:
    trade_id: str
    trade_date: str
    symbol: str
    buyer: str
    seller: str
    quantity: int
    price_cents: int


def add_member(conn, member_id: str, funds_cents: int) -> None:
    conn.execute("INSERT INTO members (member_id, funds_cents) VALUES (?, ?)",
                 (member_id, funds_cents))


def add_instrument(conn, symbol: str, multiplier: int, margin_bps: int, fee_cents: int,
                   liquid_bps: int = BPS, addon_bps: int = 0) -> None:
    conn.execute("INSERT INTO instruments VALUES (?, ?, ?, ?, ?, ?)",
                 (symbol, multiplier, margin_bps, fee_cents, liquid_bps, addon_bps))


def last_closed_day(conn) -> str | None:
    return conn.execute("SELECT MAX(close_date) FROM closed_days").fetchone()[0]


def submit_trades(conn: sqlite3.Connection, trades: list[Trade]) -> None:
    """Accept a batch of trades, all or nothing. Sending the same trade twice is harmless."""
    with transaction(conn):
        last_close = last_closed_day(conn)
        defaulted = {r[0] for r in conn.execute(
            "SELECT member_id FROM members WHERE defaulted_on IS NOT NULL")}
        for trade in trades:
            _submit_one(conn, trade, last_close, defaulted)


def _submit_one(conn, trade: Trade, last_close: str | None, defaulted: set[str]) -> None:
    fields = (trade.trade_id, trade.trade_date, trade.symbol, trade.buyer, trade.seller,
              trade.quantity, trade.price_cents)
    seen = conn.execute(
        "SELECT trade_id, trade_date, symbol, buyer, seller, quantity, price_cents "
        "FROM trades WHERE trade_id = ?", (trade.trade_id,)).fetchone()
    if seen:
        if tuple(seen) != fields:
            raise ClearingError(f"trade {trade.trade_id} was already sent with other details")
        return
    if last_close and trade.trade_date <= last_close:
        # Known limit: late trades and corrections are not supported yet (see README).
        raise ClearingError(f"{trade.trade_date} is already closed")
    bad = sorted({trade.buyer, trade.seller} & defaulted)
    reason = f"{', '.join(bad)} in default" if bad else None
    conn.execute("INSERT INTO trades VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (*fields, reason))


def close_day(conn: sqlite3.Connection, date: str, prices: dict[str, int]) -> None:
    """Run the end-of-day close in one transaction. A crash leaves the day fully open."""
    with transaction(conn):
        previous = last_closed_day(conn)
        if previous and date <= previous:
            raise ClearingError(f"cannot close {date}: {previous} is already closed")
        skipped = conn.execute(
            "SELECT MIN(trade_date) FROM trades WHERE trade_date < ? AND trade_date > ?",
            (date, previous or "")).fetchone()[0]
        if skipped:
            raise ClearingError(f"cannot close {date}: {skipped} has trades and is still open")

        conn.execute("INSERT INTO closed_days VALUES (?)", (date,))
        volumes = dict(conn.execute(
            "SELECT symbol, SUM(quantity) FROM trades "
            "WHERE trade_date = ? AND reject_reason IS NULL GROUP BY symbol", (date,)).fetchall())
        conn.executemany("INSERT INTO prices VALUES (?, ?, ?, ?)",
                         [(date, symbol, price, volumes.get(symbol, 0))
                          for symbol, price in sorted(prices.items())])
        instruments = {r["symbol"]: r for r in conn.execute("SELECT * FROM instruments")}
        _settle_positions(conn, date, previous, prices, instruments)
        if ledger.balance(conn, ledger.VARIATION) != 0:
            raise ClearingError(f"gains and losses on {date} do not cancel out")
        _call_margin(conn, date)


def _settle_positions(conn, date, previous, prices, instruments) -> None:
    """Net the trades, then post variation margin and fees for each member and instrument."""
    opening = {(r["member_id"], r["symbol"]): r["quantity"] for r in conn.execute(
        "SELECT member_id, symbol, quantity FROM positions WHERE close_date = ?", (previous,))}
    old_prices = {r["symbol"]: r["price_cents"] for r in conn.execute(
        "SELECT symbol, price_cents FROM prices WHERE price_date = ?", (previous,))}
    # One row per member and instrument: net quantity, its cost, and contracts traded.
    traded = {(r["member_id"], r["symbol"]): r for r in conn.execute("""
        SELECT member_id, symbol, SUM(signed) AS net, SUM(signed * price_cents) AS cost,
               SUM(ABS(signed)) AS volume
        FROM (SELECT buyer AS member_id, symbol, quantity AS signed, price_cents
              FROM trades WHERE trade_date = :date AND reject_reason IS NULL
              UNION ALL
              SELECT seller, symbol, -quantity, price_cents
              FROM trades WHERE trade_date = :date AND reject_reason IS NULL)
        GROUP BY member_id, symbol""", {"date": date})}

    closing = {}
    for member, symbol in sorted(opening.keys() | traded.keys()):
        if symbol not in prices:
            raise ClearingError(f"no closing price for {symbol} on {date}")
        terms, price = instruments[symbol], prices[symbol]
        start = opening.get((member, symbol), 0)
        day = traded.get((member, symbol))
        net, cost, volume = (day["net"], day["cost"], day["volume"]) if day else (0, 0, 0)

        # Old contracts gain the move since yesterday; new ones the move since their trade price.
        gain = net * price - cost
        if start:
            gain += start * (price - old_prices[symbol])
        gain *= terms["multiplier"]
        account = ledger.member_account(member)
        if gain:
            ledger.post(conn, date, "variation", f"{member} {symbol}",
                        [(ledger.VARIATION, gain), (account, -gain)])
        fee = volume * terms["fee_cents"]
        if fee:
            ledger.post(conn, date, "fee", f"{member} {symbol}",
                        [(account, fee), (ledger.FEES, -fee)])

        end = start + net
        if end:
            closing[member, symbol] = end
    _save_positions(conn, date, closing, prices, instruments)


def _save_positions(conn, date, closing, prices, instruments) -> None:
    """Store each closing position with its margin.

    If a member defaults, the house has to sell its positions. A position that is large
    next to what normally trades in a day cannot be sold quickly without pushing the price
    down, so the contracts above a share of average volume carry extra margin.
    """
    limits = _liquid_limits(conn, instruments)
    for (member, symbol), quantity in closing.items():
        terms = instruments[symbol]
        contract_value = prices[symbol] * terms["multiplier"]
        margin = percent_round_up(abs(quantity) * contract_value, terms["margin_bps"])
        excess = max(0, abs(quantity) - limits[symbol])
        excess_margin = percent_round_up(excess * contract_value, terms["margin_bps"])
        addon = percent_round_up(excess_margin, terms["addon_bps"])
        conn.execute("INSERT INTO positions VALUES (?, ?, ?, ?, ?, ?)",
                     (date, member, symbol, quantity, margin, addon))


def _liquid_limits(conn, instruments) -> dict[str, int]:
    """Contracts a member may hold in each instrument before the add-on applies."""
    days = [r[0] for r in conn.execute(
        "SELECT close_date FROM closed_days ORDER BY close_date DESC LIMIT ?", (VOLUME_DAYS,))]
    volumes = dict(conn.execute(
        "SELECT symbol, SUM(volume) FROM prices WHERE price_date >= ? GROUP BY symbol",
        (days[-1],)).fetchall())
    return {symbol: volumes.get(symbol, 0) * terms["liquid_bps"] // (BPS * len(days))
            for symbol, terms in instruments.items()}


def _call_margin(conn, date: str) -> None:
    """Ask each member to top up to its requirement. One that cannot pay defaults."""
    required = dict(conn.execute(
        "SELECT member_id, SUM(margin_cents + addon_cents) FROM positions WHERE close_date = ? "
        "GROUP BY member_id", (date,)).fetchall())
    members = conn.execute(
        "SELECT * FROM members WHERE defaulted_on IS NULL ORDER BY member_id").fetchall()
    for member in members:
        member_id = member["member_id"]
        call = required.get(member_id, 0) - ledger.collateral(conn, member_id)
        if call <= 0:
            continue
        already_paid = conn.execute(
            "SELECT COALESCE(SUM(amount_cents), 0) FROM margin_calls "
            "WHERE member_id = ? AND status = 'paid'", (member_id,)).fetchone()[0]
        can_pay = call <= member["funds_cents"] - already_paid
        conn.execute("INSERT INTO margin_calls VALUES (?, ?, ?, ?)",
                     (date, member_id, call, "paid" if can_pay else "missed"))
        if can_pay:
            ledger.post(conn, date, "margin call", member_id,
                        [(ledger.BANK, call), (ledger.member_account(member_id), -call)])
        else:
            # Known limit: the default is recorded, but its positions are not closed out
            # and nobody covers the loss yet (see README).
            conn.execute("UPDATE members SET defaulted_on = ? WHERE member_id = ?",
                         (date, member_id))
