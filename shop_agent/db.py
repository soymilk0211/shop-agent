import json
import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS faq(id INTEGER PRIMARY KEY, question TEXT NOT NULL, answer TEXT NOT NULL, category TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS conversations(
  id INTEGER PRIMARY KEY, channel TEXT NOT NULL, external_id TEXT NOT NULL,
  needs_human INTEGER DEFAULT 0, human_taken_over INTEGER DEFAULT 0,
  state TEXT DEFAULT '{}', created TEXT DEFAULT CURRENT_TIMESTAMP, updated TEXT DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(channel, external_id));
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY, conv_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  role TEXT NOT NULL, text TEXT NOT NULL, sources TEXT DEFAULT '[]', chips TEXT DEFAULT '[]',
  created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS leads(
  id INTEGER PRIMARY KEY, conv_id INTEGER, kind TEXT DEFAULT 'quote', product TEXT, quantity TEXT,
  name TEXT, contact TEXT, contact_time TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS kb_docs(id INTEGER PRIMARY KEY, title TEXT NOT NULL, kind TEXT DEFAULT 'md', created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS kb_chunks(
  id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES kb_docs(id) ON DELETE CASCADE,
  idx INTEGER NOT NULL, section TEXT DEFAULT '', text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pipeline_runs(
  id INTEGER PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP, source TEXT, conv_id INTEGER, text TEXT,
  intent TEXT, category TEXT, urgency TEXT, summary TEXT, sheet_ok INTEGER DEFAULT 0, notified_ok INTEGER DEFAULT 0,
  steps TEXT DEFAULT '[]');
CREATE TABLE IF NOT EXISTS outbox(
  id INTEGER PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP, run_id INTEGER, kind TEXT, recipient TEXT, subject TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS unanswered(
  id INTEGER PRIMARY KEY, conv_id INTEGER, text TEXT NOT NULL, reason TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS rate_hits(
  key TEXT NOT NULL, ts REAL NOT NULL);
CREATE INDEX IF NOT EXISTS rate_hits_key ON rate_hits(key, ts);
CREATE TABLE IF NOT EXISTS chatwoot_map(
  conv_id INTEGER PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE, contact TEXT NOT NULL, cw_conv INTEGER NOT NULL, synced INTEGER DEFAULT 0);
"""


class DB:
    """Thin sqlite wrapper; one shared connection guarded by a lock (small-shop scale)."""

    def __init__(self, path: str):
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.lock = threading.RLock()
        with self.lock:
            self.conn.executescript(SCHEMA)
        self.version = 0  # bumped on FAQ/doc edits so the retrieval index rebuilds

    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql, args=()) -> int:
        with self.lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur.lastrowid

    # settings
    def get(self, key, default=""):
        r = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return r["value"] if r else default

    def set(self, key, value):
        self.x("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def touch(self):
        self.version += 1

    def state(self, conv_id) -> dict:
        r = self.one("SELECT state FROM conversations WHERE id=?", (conv_id,))
        return json.loads(r["state"]) if r else {}
