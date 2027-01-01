"""Command line: simulate, report, verify and web."""

import argparse
import os
import time

from . import reports, simulator
from .checks import run_checks
from .db import connect
from .money import show


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="clearinghouse", description=__doc__)
    parser.add_argument("--db", default="run.db", help="database file (default: run.db)")
    commands = parser.add_subparsers(dest="command", required=True)
    defaults = simulator.Settings()
    sim = commands.add_parser("simulate", help="run made-up trading days; resumes if stopped")
    sim.add_argument("--days", type=int, default=defaults.days)
    sim.add_argument("--trades-per-day", type=int, default=defaults.trades_per_day)
    sim.add_argument("--members", type=int, default=defaults.members)
    sim.add_argument("--seed", type=int, default=defaults.seed)
    sim.add_argument("--shock-day", type=int, default=defaults.shock_day,
                     help="day number on which prices gap 40%% down (default: never)")
    commands.add_parser("report", help="print the members' balances")
    commands.add_parser("verify", help="run the checks; exit code 1 if any fails")
    web = commands.add_parser("web", help="open the results in a local web page")
    web.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    if args.command != "simulate" and not os.path.exists(args.db):
        parser.error(f"{args.db} does not exist; run 'simulate' first")
    if args.command == "web":
        from .web import make_server
        print(f"Open http://127.0.0.1:{args.port} (Ctrl+C to stop)")
        try:
            make_server(args.db, args.port).serve_forever()
        except KeyboardInterrupt:
            pass
        return 0

    conn = connect(args.db)
    if args.command == "simulate":
        started = time.perf_counter()
        closed = simulator.run(conn, simulator.Settings(
            args.days, args.trades_per_day, args.members, args.seed, args.shock_day))
        print(f"Closed {closed} days in {time.perf_counter() - started:.1f}s. Saved in {args.db}.")
    elif args.command == "report":
        print(f"{'Member':<8}{'Collateral':>20}{'Margin needed':>20}{'Gain or loss':>20}  Status")
        for m in reports.member_summary(conn):
            status = f"defaulted {m['defaulted_on']}" if m["defaulted_on"] else "good"
            print(f"{m['member_id']:<8}{show(m['collateral']):>20}{show(m['margin']):>20}"
                  f"{show(m['gain']):>20}  {status}")
    else:
        results = run_checks(conn)
        for name, ok, detail in results:
            print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f" ({detail})"))
        return 0 if all(ok for _, ok, _ in results) else 1
    return 0
