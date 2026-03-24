"""RaktSetu v4 — SQLite schema"""
import sqlite3, os
from flask import g

DATABASE = os.path.join(os.path.dirname(__file__), "instance", "raktsetu.db")

def get_db():
    db = getattr(g, "_database", None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    return db

def init_db():
    os.makedirs(os.path.dirname(DATABASE), exist_ok=True)
    conn = sqlite3.connect(DATABASE)
    c    = conn.cursor()

    # Users — authentication + Aadhaar hash
    c.execute("""CREATE TABLE IF NOT EXISTS users(
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        name          TEXT NOT NULL,
        email         TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        aadhaar_hash  TEXT UNIQUE NOT NULL,
        created_at    DATETIME DEFAULT CURRENT_TIMESTAMP)""")

    # Donors — full profile
    c.execute("""CREATE TABLE IF NOT EXISTS donors(
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id         INTEGER UNIQUE NOT NULL REFERENCES users(id),
        blood_group     TEXT NOT NULL,
        city            TEXT,
        phone           TEXT,
        disease_history TEXT DEFAULT '',
        last_donation   DATE,
        latitude        REAL DEFAULT 18.4088,
        longitude       REAL DEFAULT 76.5604,
        is_available    INTEGER DEFAULT 1,
        flagged         INTEGER DEFAULT 0,
        created_at      DATETIME DEFAULT CURRENT_TIMESTAMP)""")

    # Emergency broadcast log
    c.execute("""CREATE TABLE IF NOT EXISTS emergency_requests(
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id         INTEGER REFERENCES users(id),
        blood_group     TEXT,
        hospital        TEXT,
        patient_name    TEXT,
        units_needed    INTEGER DEFAULT 1,
        donors_notified INTEGER DEFAULT 0,
        latitude        REAL,
        longitude       REAL,
        created_at      DATETIME DEFAULT CURRENT_TIMESTAMP)""")

    # Activity feed for dashboard
    c.execute("""CREATE TABLE IF NOT EXISTS activity_log(
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        activity   TEXT NOT NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP)""")

    # ── NEW: Blood request system ──────────────────────────────────────────
    # Allows a seeker to send a private blood request to a donor.
    # Status: pending | accepted | rejected
    c.execute("""CREATE TABLE IF NOT EXISTS blood_requests(
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        requester_id INTEGER NOT NULL REFERENCES users(id),
        donor_id     INTEGER NOT NULL REFERENCES users(id),
        blood_group  TEXT NOT NULL,
        message      TEXT DEFAULT '',
        status       TEXT DEFAULT 'pending',
        created_at   DATETIME DEFAULT CURRENT_TIMESTAMP)""")

    conn.commit(); conn.close()
    print("✅  RaktSetu v5 database initialised.")
