-- All amounts and prices are whole cents. All dates are ISO text (YYYY-MM-DD).

CREATE TABLE members (
    member_id     TEXT PRIMARY KEY,
    funds_cents   INTEGER NOT NULL CHECK (funds_cents >= 0),  -- cash it can bring in total
    defaulted_on  TEXT                                        -- NULL while in good standing
) STRICT;

CREATE TABLE instruments (
    symbol      TEXT PRIMARY KEY,
    multiplier  INTEGER NOT NULL CHECK (multiplier > 0),      -- units per contract
    margin_bps  INTEGER NOT NULL CHECK (margin_bps > 0),      -- initial margin rate
    fee_cents   INTEGER NOT NULL CHECK (fee_cents >= 0),      -- per contract, each side
    -- Position allowed before extra margin applies, as a share of average daily volume,
    -- and the extra rate on the contracts above it. 10000 means 100%.
    liquid_bps  INTEGER NOT NULL CHECK (liquid_bps >= 0),
    addon_bps   INTEGER NOT NULL CHECK (addon_bps >= 0)
) STRICT;

CREATE TABLE trades (
    trade_id     TEXT PRIMARY KEY,
    trade_date   TEXT NOT NULL,
    symbol       TEXT NOT NULL REFERENCES instruments,
    buyer        TEXT NOT NULL REFERENCES members,
    seller       TEXT NOT NULL REFERENCES members,
    quantity     INTEGER NOT NULL CHECK (quantity > 0),
    price_cents  INTEGER NOT NULL CHECK (price_cents > 0),
    reject_reason TEXT,                                       -- NULL when accepted
    CHECK (buyer <> seller)
) STRICT;
CREATE INDEX trades_by_date ON trades (trade_date, symbol);

CREATE TABLE prices (
    price_date   TEXT NOT NULL,
    symbol       TEXT NOT NULL REFERENCES instruments,
    price_cents  INTEGER NOT NULL CHECK (price_cents > 0),
    volume       INTEGER NOT NULL CHECK (volume >= 0),        -- contracts traded that day
    PRIMARY KEY (price_date, symbol)
) STRICT;

-- One row per finished day. A date in this table is closed for good.
CREATE TABLE closed_days (close_date TEXT PRIMARY KEY) STRICT;

-- End-of-day net position of each member, after netting all its trades.
CREATE TABLE positions (
    close_date  TEXT NOT NULL REFERENCES closed_days,
    member_id   TEXT NOT NULL REFERENCES members,
    symbol      TEXT NOT NULL REFERENCES instruments,
    quantity    INTEGER NOT NULL,                             -- positive long, negative short
    margin_cents INTEGER NOT NULL CHECK (margin_cents >= 0),  -- flat rate on the whole position
    addon_cents  INTEGER NOT NULL CHECK (addon_cents >= 0),   -- extra for illiquidity
    PRIMARY KEY (close_date, member_id, symbol)
) STRICT;

CREATE TABLE margin_calls (
    close_date    TEXT NOT NULL REFERENCES closed_days,
    member_id     TEXT NOT NULL REFERENCES members,
    amount_cents  INTEGER NOT NULL CHECK (amount_cents > 0),
    status        TEXT NOT NULL CHECK (status IN ('paid', 'missed')),
    PRIMARY KEY (close_date, member_id)
) STRICT;

-- The double-entry ledger. Each entry has two or more postings that sum to zero.
-- Debits are positive, credits are negative.
CREATE TABLE entries (
    entry_id    INTEGER PRIMARY KEY,
    entry_date  TEXT NOT NULL,
    kind        TEXT NOT NULL,
    memo        TEXT NOT NULL
) STRICT;

CREATE TABLE postings (
    entry_id      INTEGER NOT NULL REFERENCES entries,
    account       TEXT NOT NULL,
    amount_cents  INTEGER NOT NULL
) STRICT;
CREATE INDEX postings_by_account ON postings (account, amount_cents);
CREATE INDEX postings_by_entry ON postings (entry_id);

-- The ledger is append-only: mistakes are fixed with new entries, never by editing.
CREATE TRIGGER entries_no_update BEFORE UPDATE ON entries
BEGIN SELECT RAISE(ABORT, 'ledger entries cannot be changed'); END;
CREATE TRIGGER entries_no_delete BEFORE DELETE ON entries
BEGIN SELECT RAISE(ABORT, 'ledger entries cannot be deleted'); END;
CREATE TRIGGER postings_no_update BEFORE UPDATE ON postings
BEGIN SELECT RAISE(ABORT, 'ledger postings cannot be changed'); END;
CREATE TRIGGER postings_no_delete BEFORE DELETE ON postings
BEGIN SELECT RAISE(ABORT, 'ledger postings cannot be deleted'); END;
