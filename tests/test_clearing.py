"""Small cases worked out by hand. Prices and amounts are in cents."""

import pytest

from clearinghouse import clearing, ledger
from clearinghouse.checks import run_checks
from clearinghouse.clearing import ClearingError, Trade

D1, D2, D3 = "2030-01-01", "2030-01-02", "2030-01-03"


def trade(id="T1", date=D1, buyer="ANA", seller="BEN", quantity=10, price=1_000):
    return Trade(id, date, "CORN", buyer, seller, quantity, price)


def position(conn, date, member):
    row = conn.execute("SELECT quantity FROM positions WHERE close_date = ? AND member_id = ?",
                       (date, member)).fetchone()
    return row["quantity"] if row else 0


def gain(conn, date, member):
    """Variation margin received by a member on a date."""
    return -conn.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) FROM postings JOIN entries USING (entry_id) "
        "WHERE entry_date = ? AND kind = 'variation' AND account = ?",
        (date, f"MEMBER:{member}")).fetchone()[0]


def test_two_days_by_hand(conn):
    clearing.submit_trades(conn, [trade()])
    clearing.close_day(conn, D1, {"CORN": 1_020})
    # 10 contracts x 10 units x 20 cents = 2,000. Fee 10 x 50 = 500 each.
    assert (gain(conn, D1, "ANA"), gain(conn, D1, "BEN")) == (2_000, -2_000)
    assert ledger.balance(conn, ledger.FEES) == -1_000
    # Margin: 10% of 10 x 10 x 1,020 = 10,200. Both are topped up to exactly that.
    assert ledger.collateral(conn, "ANA") == ledger.collateral(conn, "BEN") == 10_200

    clearing.close_day(conn, D2, {"CORN": 1_005})
    assert (gain(conn, D2, "ANA"), gain(conn, D2, "BEN")) == (-1_500, 1_500)
    assert ledger.collateral(conn, "ANA") == 10_050  # 8,700 left, called up to 10,050
    assert ledger.collateral(conn, "BEN") == 11_700  # excess stays with the house
    assert all(ok for _, ok, _ in run_checks(conn))


def test_trades_net_to_one_position(conn):
    clearing.submit_trades(conn, [
        trade("T1", quantity=10), trade("T2", buyer="BEN", seller="ANA", quantity=4),
        trade("T3", buyer="BEN", seller="ANA", quantity=6)])
    clearing.close_day(conn, D1, {"CORN": 1_100})
    assert position(conn, D1, "ANA") == position(conn, D1, "BEN") == 0
    assert gain(conn, D1, "ANA") == 0


def test_missed_call_is_a_default_and_blocks_new_trades(conn):
    # CAT has 11,000. It needs 10,000 margin plus 500 in fees, then loses 10,000.
    clearing.submit_trades(conn, [trade(buyer="CAT")])
    clearing.close_day(conn, D1, {"CORN": 1_000})
    clearing.close_day(conn, D2, {"CORN": 900})
    assert conn.execute("SELECT defaulted_on FROM members WHERE member_id = 'CAT'"
                        ).fetchone()[0] == D2
    clearing.submit_trades(conn, [trade("T2", D3, buyer="CAT")])
    clearing.close_day(conn, D3, {"CORN": 900})
    assert conn.execute("SELECT reject_reason FROM trades WHERE trade_id = 'T2'"
                        ).fetchone()[0] == "CAT in default"
    assert position(conn, D3, "CAT") == 10  # known limit: still open
    assert all(ok for _, ok, _ in run_checks(conn))


def test_same_trade_twice_counts_once(conn):
    clearing.submit_trades(conn, [trade(), trade()])
    clearing.close_day(conn, D1, {"CORN": 1_000})
    clearing.submit_trades(conn, [trade()])
    assert position(conn, D1, "ANA") == 10


def test_same_id_with_other_details_is_refused(conn):
    clearing.submit_trades(conn, [trade()])
    with pytest.raises(ClearingError, match="other details"):
        clearing.submit_trades(conn, [trade("T9"), trade(quantity=11)])
    assert conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 1  # T9 rolled back


def test_closed_days_stay_closed(conn):
    clearing.close_day(conn, D2, {"CORN": 1_000})
    with pytest.raises(ClearingError, match="already closed"):
        clearing.submit_trades(conn, [trade(date=D1)])
    with pytest.raises(ClearingError, match="already closed"):
        clearing.close_day(conn, D2, {"CORN": 1_000})


def test_cannot_skip_a_day_with_trades(conn):
    clearing.submit_trades(conn, [trade()])
    with pytest.raises(ClearingError, match="still open"):
        clearing.close_day(conn, D2, {"CORN": 1_000})


def test_failed_close_changes_nothing(conn):
    clearing.submit_trades(conn, [trade()])
    with pytest.raises(ClearingError, match="no closing price"):
        clearing.close_day(conn, D1, {})
    assert clearing.last_closed_day(conn) is None
    clearing.close_day(conn, D1, {"CORN": 1_000})
    assert position(conn, D1, "ANA") == 10


def add_ons(conn, date):
    return {r["member_id"]: (r["margin_cents"], r["addon_cents"])
            for r in conn.execute("SELECT * FROM positions WHERE close_date = ?", (date,))}


def test_position_too_big_for_the_market_pays_double_on_the_excess(conn):
    # RICE: 10 units, 10% margin, no fee, double margin above 30% of average daily volume.
    clearing.add_instrument(conn, "RICE", 10, 1_000, 0, 3_000, 10_000)
    clearing.submit_trades(conn, [
        Trade("R1", D1, "RICE", "ANA", "BEN", 8, 1_000),
        Trade("R2", D1, "RICE", "CAT", "BEN", 3, 1_000)])
    clearing.close_day(conn, D1, {"RICE": 1_000})
    # 11 contracts traded, so the limit is 3 whole contracts. One contract needs 1,000.
    assert add_ons(conn, D1) == {"ANA": (8_000, 5_000), "BEN": (11_000, 8_000), "CAT": (3_000, 0)}
    assert ledger.collateral(conn, "ANA") == 13_000  # the call includes the add-on

    # Nobody trades on day 2. Average volume halves to 5.5, so the limit drops to 1.
    clearing.close_day(conn, D2, {"RICE": 1_000})
    assert add_ons(conn, D2) == {
        "ANA": (8_000, 7_000), "BEN": (11_000, 10_000), "CAT": (3_000, 2_000)}
    assert all(ok for _, ok, _ in run_checks(conn))


def test_add_on_alone_can_cause_a_default(conn):
    clearing.add_instrument(conn, "RICE", 10, 1_000, 0, 3_000, 10_000)
    clearing.submit_trades(conn, [Trade("R1", D1, "RICE", "CAT", "BEN", 10, 1_000)])
    clearing.close_day(conn, D1, {"RICE": 1_000})
    # CAT can pay the normal 10,000 but not the extra 7,000.
    call = conn.execute("SELECT * FROM margin_calls WHERE member_id = 'CAT'").fetchone()
    assert (call["amount_cents"], call["status"]) == (17_000, "missed")
