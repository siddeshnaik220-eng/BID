import os
import re
import sqlite3
import threading
from decimal import Decimal

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS teams (
    team_id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_name TEXT NOT NULL UNIQUE,
    owner_name TEXT,
    purse NUMERIC NOT NULL DEFAULT 10000000.00,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'viewer' CHECK(role IN ('admin','team','player','viewer')),
    team_id INTEGER REFERENCES teams(team_id) ON DELETE SET NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS auction_sets (
    set_id INTEGER PRIMARY KEY AUTOINCREMENT,
    set_name TEXT NOT NULL,
    description TEXT,
    status TEXT DEFAULT 'upcoming' CHECK(status IN ('upcoming','active','completed'))
);

CREATE TABLE IF NOT EXISTS players (
    player_id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_name TEXT NOT NULL,
    age INTEGER,
    country TEXT,
    role TEXT,
    base_price NUMERIC NOT NULL DEFAULT 100000.00,
    set_id INTEGER,
    status TEXT DEFAULT 'available' CHECK(status IN ('available','sold','unsold')),
    FOREIGN KEY (set_id) REFERENCES auction_sets(set_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS player_statistics (
    stat_id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_id INTEGER NOT NULL UNIQUE,
    matches_played INTEGER DEFAULT 0,
    runs_scored INTEGER DEFAULT 0,
    wickets_taken INTEGER DEFAULT 0,
    batting_average NUMERIC DEFAULT 0,
    FOREIGN KEY (player_id) REFERENCES players(player_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS bids (
    bid_id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    bid_amount NUMERIC NOT NULL,
    bid_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (player_id) REFERENCES players(player_id) ON DELETE CASCADE,
    FOREIGN KEY (team_id) REFERENCES teams(team_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_player_bid ON bids (player_id, bid_amount);

CREATE TABLE IF NOT EXISTS sold_players (
    sale_id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_id INTEGER NOT NULL UNIQUE,
    team_id INTEGER NOT NULL,
    sold_price NUMERIC NOT NULL,
    sold_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (player_id) REFERENCES players(player_id),
    FOREIGN KEY (team_id) REFERENCES teams(team_id)
);

CREATE VIEW IF NOT EXISTS auction_summary AS
SELECT p.player_id, p.player_name, p.role, p.base_price, p.status,
       t.team_name AS sold_to, sp.sold_price
FROM players p
LEFT JOIN sold_players sp ON p.player_id = sp.player_id
LEFT JOIN teams t ON sp.team_id = t.team_id;

CREATE TRIGGER IF NOT EXISTS after_player_sale
AFTER INSERT ON sold_players
FOR EACH ROW
BEGIN
    UPDATE players SET status = 'sold' WHERE player_id = NEW.player_id;
END;
"""

SEED_SQL = """
INSERT OR IGNORE INTO teams (team_name, owner_name, purse) VALUES
('Bengaluru Blasters','Aarav Rao',10000000),
('Mumbai Mavericks','Ishaan Shah',10000000),
('Chennai Chargers','Kavin Kumar',10000000),
('Delhi Dynamos','Reyansh Mehta',10000000);

INSERT INTO auction_sets (set_name, description, status)
SELECT 'Marquee Players','Top-rated players in the opening set','active'
WHERE NOT EXISTS (SELECT 1 FROM auction_sets WHERE set_name='Marquee Players');

INSERT INTO auction_sets (set_name, description, status)
SELECT 'All-Rounders','Batting and bowling all-rounders','upcoming'
WHERE NOT EXISTS (SELECT 1 FROM auction_sets WHERE set_name='All-Rounders');

INSERT INTO players (player_name,age,country,role,base_price,set_id)
SELECT 'Arjun Nair',25,'India','Batter',500000,set_id FROM auction_sets WHERE set_name='Marquee Players'
AND NOT EXISTS (SELECT 1 FROM players WHERE player_name='Arjun Nair');

INSERT INTO players (player_name,age,country,role,base_price,set_id)
SELECT 'Dev Malhotra',28,'India','Fast Bowler',400000,set_id FROM auction_sets WHERE set_name='Marquee Players'
AND NOT EXISTS (SELECT 1 FROM players WHERE player_name='Dev Malhotra');

INSERT INTO players (player_name,age,country,role,base_price,set_id)
SELECT 'Noah Williams',26,'Australia','All-Rounder',600000,set_id FROM auction_sets WHERE set_name='All-Rounders'
AND NOT EXISTS (SELECT 1 FROM players WHERE player_name='Noah Williams');

INSERT OR IGNORE INTO player_statistics (player_id,matches_played,runs_scored,wickets_taken,batting_average)
SELECT player_id,42,1250,3,34.72 FROM players WHERE player_name='Arjun Nair';

INSERT OR IGNORE INTO player_statistics (player_id,matches_played,runs_scored,wickets_taken,batting_average)
SELECT player_id,31,180,48,12.00 FROM players WHERE player_name='Dev Malhotra';

INSERT OR IGNORE INTO player_statistics (player_id,matches_played,runs_scored,wickets_taken,batting_average)
SELECT player_id,55,980,27,29.40 FROM players WHERE player_name='Noah Williams';
"""


def _normalize_param(value):
    return float(value) if isinstance(value, Decimal) else value


class SQLiteCompatCursor:
    """Wraps sqlite3.Cursor to accept MySQL-style placeholders and dictionary rows."""

    def __init__(self, cursor, dictionary=False):
        self._cursor = cursor
        self._dictionary = dictionary

    def execute(self, sql, params=()):
        translated = re.sub(r"\s+FOR\s+UPDATE\b", "", sql, flags=re.IGNORECASE).replace("%s", "?")
        bound = tuple(_normalize_param(p) for p in params) if params else ()
        return self._cursor.execute(translated, bound)

    def fetchone(self):
        row = self._cursor.fetchone()
        if row is None:
            return None
        return dict(row) if self._dictionary else tuple(row)

    def fetchall(self):
        rows = self._cursor.fetchall()
        if self._dictionary:
            return [dict(r) for r in rows]
        return [tuple(r) for r in rows]

    @property
    def lastrowid(self):
        return self._cursor.lastrowid

    def close(self):
        self._cursor.close()


class SQLiteCompatConnection:
    """Wraps sqlite3.Connection to match the subset of mysql.connector used by app.py."""

    def __init__(self, conn):
        self._conn = conn

    def cursor(self, dictionary=False):
        return SQLiteCompatCursor(self._conn.cursor(), dictionary=dictionary)

    def start_transaction(self):
        self._conn.execute("BEGIN IMMEDIATE")

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


_init_lock = threading.Lock()
_initialized_dbs = set()


def _migrate_users_table_if_needed(conn):
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='users'"
    ).fetchone()
    if not row or not row[0]:
        return
    ddl = row[0]
    if "'team'" in ddl and "'player'" in ddl and "team_id" in ddl:
        return
    has_team_id = "team_id" in ddl
    team_col = "team_id" if has_team_id else "NULL"
    conn.executescript(
        f"""
        PRAGMA foreign_keys = OFF;
        BEGIN TRANSACTION;
        CREATE TABLE users_migrated (
            user_id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'viewer' CHECK(role IN ('admin','team','player','viewer')),
            team_id INTEGER REFERENCES teams(team_id) ON DELETE SET NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO users_migrated (user_id, username, email, password_hash, role, team_id, created_at)
        SELECT user_id, username, email, password_hash, role, {team_col}, created_at FROM users;
        DROP TABLE users;
        ALTER TABLE users_migrated RENAME TO users;
        COMMIT;
        PRAGMA foreign_keys = ON;
        """
    )


def init_sqlite_db(db_path):
    """Initialize SQLite schema and seed demo data when the database is brand new."""
    abs_path = os.path.abspath(db_path)
    is_new = not os.path.exists(abs_path) or os.path.getsize(abs_path) == 0
    with _init_lock:
        if not is_new and abs_path in _initialized_dbs:
            return
        conn = sqlite3.connect(abs_path, timeout=10.0)
        try:
            # DELETE journal mode flushes every commit directly into the main .db file
            # so external SQLite viewers (e.g. DB Browser for SQLite) see changes immediately.
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.execute("PRAGMA journal_mode = DELETE")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.executescript(SCHEMA_SQL)
            _migrate_users_table_if_needed(conn)
            if is_new:
                conn.executescript(SEED_SQL)
            conn.commit()
            _initialized_dbs.add(abs_path)
        finally:
            conn.close()


def get_sqlite_connection(db_path):
    """Return an initialized SQLite connection wrapped for app.py."""
    init_sqlite_db(db_path)
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return SQLiteCompatConnection(conn)
