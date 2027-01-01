"""A small read-only web page over a finished run. Standard library only."""

from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import unquote

from . import reports
from .checks import run_checks
from .db import connect
from .money import show

STYLE = """
body{font:15px/1.5 system-ui,sans-serif;max-width:960px;margin:2rem auto;padding:0 1rem;color:#1b2430}
table{border-collapse:collapse;width:100%;margin:.5rem 0 2rem}
th,td{padding:.4rem .6rem;border-bottom:1px solid #dde2e8;text-align:right}
th:first-child,td:first-child{text-align:left} th{font-weight:600;color:#55606e}
td{font-variant-numeric:tabular-nums} .bad{color:#b3261e} .good{color:#1b6e3c} a{color:#1a56b0}
"""


def table(headers: list[str], rows: list[list[str]]) -> str:
    """Cells must already be safe HTML."""
    head = "".join(f"<th>{h}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def page(title: str, body: str) -> str:
    return (f"<!doctype html><html lang=en><meta charset=utf-8><title>{escape(title)}</title>"
            f"<style>{STYLE}</style><h1>{escape(title)}</h1>{body}")


def home(conn) -> str:
    t = reports.totals(conn)
    members = [[
        f'<a href="/member/{escape(m["member_id"])}">{escape(m["member_id"])}</a>',
        show(m["collateral"]), show(m["margin"]), show(m["gain"]),
        f'<span class=bad>Defaulted {m["defaulted_on"]}</span>' if m["defaulted_on"] else "Good",
    ] for m in reports.member_summary(conn)]
    checks = [[escape(name), "<span class=good>Pass</span>" if ok
               else f"<span class=bad>Fail: {escape(detail)}</span>"]
              for name, ok, detail in run_checks(conn)]
    return page("Clearing house", (
        f"<p>{t['days']} days closed, last {t['last_day'] or 'none'}. "
        f"{t['accepted']:,} trades accepted, {t['rejected']:,} rejected, "
        f"{t['entries']:,} ledger entries.</p>"
        "<h2>Members</h2>"
        + table(["Member", "Collateral held", "Margin needed", "Gain or loss", "Status"], members)
        + "<h2>Checks</h2>" + table(["Check", "Result"], checks)))


def member(conn, member_id: str) -> str | None:
    if not conn.execute("SELECT 1 FROM members WHERE member_id = ?", (member_id,)).fetchone():
        return None
    positions = [[escape(r["symbol"]), f"{r['quantity']:,}", show(r["price_cents"]),
                  show(r["value_cents"]), show(r["margin_cents"]),
                  show(r["addon_cents"])]
                 for r in reports.open_positions(conn, member_id)]
    lines = [[r["entry_date"], escape(r["kind"]), escape(r["memo"]), show(r["amount_cents"])]
             for r in reports.statement(conn, member_id)]
    return page(f"Member {member_id}", (
        '<p><a href="/">All members</a></p><h2>Open positions</h2>'
        + table(["Instrument", "Contracts", "Price", "Value", "Margin", "Illiquidity add-on"], positions)
        + "<h2>Latest 50 ledger lines</h2>" + table(["Date", "Type", "Detail", "Amount"], lines)))


def make_server(db_path: str, port: int) -> HTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            conn = connect(db_path)
            try:
                if self.path == "/":
                    html = home(conn)
                elif self.path.startswith("/member/"):
                    html = member(conn, unquote(self.path.removeprefix("/member/")))
                else:
                    html = None
            finally:
                conn.close()
            self.send_response(200 if html else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write((html or page("Not found", "")).encode())

        def log_message(self, *args):
            pass

    return HTTPServer(("127.0.0.1", port), Handler)
