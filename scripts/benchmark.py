"""Time each part of a run. Usage: python scripts/benchmark.py [days] [trades per day] [members]"""

import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from clearinghouse import clearing, simulator
from clearinghouse.checks import run_checks
from clearinghouse.db import connect


def main() -> None:
    given = [int(a) for a in sys.argv[1:]]
    days, per_day, members = given + [250, 4000, 8][len(given):]
    settings = simulator.Settings(days=days, trades_per_day=per_day, members=members)
    with tempfile.TemporaryDirectory() as folder:
        conn = connect(f"{folder}/bench.db")
        simulator.setup(conn, settings)
        accept = close = 0.0
        for day, trades, prices in simulator.generate(settings):
            start = time.perf_counter()
            clearing.submit_trades(conn, trades)
            middle = time.perf_counter()
            clearing.close_day(conn, day, prices)
            accept += middle - start
            close += time.perf_counter() - middle
        start = time.perf_counter()
        passed = all(ok for _, ok, _ in run_checks(conn))
        check = time.perf_counter() - start
        rejected = conn.execute(
            "SELECT COUNT(*) FROM trades WHERE reject_reason IS NOT NULL").fetchone()[0]
        conn.close()
    print(f"{days * per_day:,} trades over {days} days, {members} members, {rejected:,} rejected")
    print(f"accept {accept:.1f}s, close {close:.1f}s, check {check:.1f}s, "
          f"checks {'pass' if passed else 'FAIL'}")


if __name__ == "__main__":
    main()
