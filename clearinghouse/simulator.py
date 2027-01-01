"""Made-up markets. The same settings always give the same members, prices and trades."""

import random
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from math import isqrt

from . import clearing
from .clearing import Trade
from .db import transaction

# Contracts above 20% of average daily volume carry double margin.
LIQUID_BPS, ADDON_BPS = 2_000, 10_000
INSTRUMENTS = [  # symbol, multiplier, margin rate (bps), fee (cents), first price (cents), share of trades
    ("WHEAT", 50, 800, 45, 61_250, 25),
    ("CRUDE", 100, 1_200, 60, 7_840, 25),
    ("INDEX", 10, 600, 85, 412_500, 25),
    ("BOND", 100, 250, 30, 10_960, 23),
    ("CORP", 100, 500, 40, 8_450, 2),  # corporate bond that hardly trades
]
FIRST_DAY = date(2030, 1, 1)


@dataclass(frozen=True)
class Settings:
    days: int = 20
    trades_per_day: int = 500
    members: int = 8
    seed: int = 7
    shock_day: int = 0  # on this day prices gap 40% down; 0 means never


def business_days(count: int) -> Iterator[str]:
    day = FIRST_DAY
    while count:
        if day.weekday() < 5:
            yield day.isoformat()
            count -= 1
        day += timedelta(days=1)


def generate(s: Settings) -> Iterator[tuple[str, list[Trade], dict[str, int]]]:
    """Yield (date, trades, closing prices) for each day."""
    rng = random.Random(s.seed)
    names = [f"M{i:02d}" for i in range(1, s.members + 1)]
    prices = {symbol: first for symbol, _, _, _, first, _ in INSTRUMENTS}
    weights = [share for *_, share in INSTRUMENTS]
    for number, day in enumerate(business_days(s.days), start=1):
        opening = dict(prices)
        for symbol, price in opening.items():
            price = round(price * (1 + rng.gauss(0, 0.012)))
            if number == s.shock_day:
                price = price * 6 // 10
            prices[symbol] = max(1, price)
        trades = []
        for i in range(s.trades_per_day):
            symbol = rng.choices(list(prices), weights)[0]
            low, high = sorted((opening[symbol], prices[symbol]))
            buyer, seller = rng.sample(names, 2)
            trades.append(Trade(f"{day}-{i:07d}", day, symbol, buyer, seller,
                                rng.randint(1, 20), rng.randint(low, high)))
        yield day, trades, dict(prices)


def setup(conn, s: Settings) -> None:
    """Create the instruments and members, unless the database already has them."""
    if s.members < 2:
        raise ValueError("a market needs at least two members")
    with transaction(conn):
        if not conn.execute("SELECT 1 FROM members").fetchone():
            for symbol, multiplier, margin_bps, fee, _, _ in INSTRUMENTS:
                clearing.add_instrument(conn, symbol, multiplier, margin_bps, fee,
                                        LIQUID_BPS, ADDON_BPS)
            rng = random.Random(f"funds-{s.seed}")
            # 5 to 9 million each by default. Positions grow roughly with the square root of
            # daily trades, and losses pile up over time, so bigger runs need richer members.
            scale = max(1, isqrt(s.trades_per_day // Settings.trades_per_day))
            scale *= max(1, s.days // Settings.days)
            for i in range(1, s.members + 1):
                funds = rng.randint(50, 90) * 10_000_000 * scale
                clearing.add_member(conn, f"M{i:02d}", funds)


def run(conn, s: Settings) -> int:
    """Run the simulation, skipping days already closed. Returns how many days it closed."""
    setup(conn, s)
    done = clearing.last_closed_day(conn) or ""
    closed = 0
    for day, trades, prices in generate(s):
        if day > done:
            clearing.submit_trades(conn, trades)
            clearing.close_day(conn, day, prices)
            closed += 1
    return closed
