import subprocess
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from clearinghouse import simulator
from clearinghouse.checks import run_checks
from clearinghouse.cli import main
from clearinghouse.db import connect
from clearinghouse.simulator import Settings
from clearinghouse.web import make_server

TABLES = ("members", "trades", "prices", "closed_days", "positions", "margin_calls",
          "entries", "postings")


def contents(conn):
    return {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY rowid")]
            for t in TABLES}


@pytest.mark.parametrize("seed", range(5))
@pytest.mark.parametrize("shock_day", [0, 6])
def test_random_markets_match_the_reference(tmp_path, seed, shock_day):
    conn = connect(str(tmp_path / "run.db"))
    simulator.run(conn, Settings(days=10, trades_per_day=200, seed=seed, shock_day=shock_day))
    assert [name for name, ok, _ in run_checks(conn) if not ok] == []


def test_shock_causes_defaults(tmp_path):
    conn = connect(str(tmp_path / "run.db"))
    simulator.run(conn, Settings(seed=1, shock_day=10))
    defaults = conn.execute(
        "SELECT COUNT(*) FROM members WHERE defaulted_on IS NOT NULL").fetchone()[0]
    assert 0 < defaults < 8


def test_checks_catch_one_wrong_cent(tmp_path):
    conn = connect(str(tmp_path / "run.db"))
    simulator.run(conn, Settings(days=2, trades_per_day=20))
    conn.execute("DROP TRIGGER postings_no_update")
    conn.execute("UPDATE postings SET amount_cents = amount_cents + 1 WHERE rowid = "
                 "(SELECT MIN(rowid) FROM postings WHERE account LIKE 'MEMBER:%')")
    failed = {name for name, ok, _ in run_checks(conn) if not ok}
    assert "Balances match the reference" in failed
    assert "Every ledger entry balances" in failed


def test_checks_catch_a_wrong_add_on(tmp_path):
    conn = connect(str(tmp_path / "run.db"))
    simulator.run(conn, Settings(days=2, trades_per_day=20))
    conn.execute("UPDATE positions SET addon_cents = addon_cents + 1")
    assert [name for name, ok, _ in run_checks(conn) if not ok] == [
        "Last day's margin matches the reference"]


def test_killed_run_resumes_to_the_same_books(tmp_path):
    """Kill the process with SIGKILL at several moments, resume, and compare every row."""
    settings = Settings(days=30, trades_per_day=300)
    clean = connect(str(tmp_path / "clean.db"))
    simulator.run(clean, settings)

    path = str(tmp_path / "killed.db")
    command = [sys.executable, "-m", "clearinghouse", "--db", path, "simulate",
               "--days", "30", "--trades-per-day", "300"]
    for closed_days in (2, 9, 17):
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL)
        watcher = connect(path)
        deadline = time.monotonic() + 30
        while watcher.execute("SELECT COUNT(*) FROM closed_days").fetchone()[0] < closed_days:
            assert process.poll() is None and time.monotonic() < deadline
        process.kill()
        process.wait()
        watcher.close()
    killed = connect(path)
    assert 17 <= killed.execute("SELECT COUNT(*) FROM closed_days").fetchone()[0] < 30
    simulator.run(killed, settings)
    assert contents(killed) == contents(clean)


def test_command_line_and_web_page(tmp_path, capsys):
    path = str(tmp_path / "run.db")
    assert main(["--db", path, "simulate", "--days", "3", "--trades-per-day", "50"]) == 0
    assert main(["--db", path, "report"]) == 0
    assert main(["--db", path, "verify"]) == 0
    assert "M01" in capsys.readouterr().out

    server = make_server(path, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        assert "3 days closed" in urlopen(base).read().decode()
        assert "Open positions" in urlopen(base + "/member/M01").read().decode()
        with pytest.raises(HTTPError, match="404"):
            urlopen(base + "/member/nobody")
    finally:
        server.shutdown()
        server.server_close()
