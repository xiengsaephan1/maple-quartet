"""Private durable checkpoints and irreversible-action journal. No game writes."""
import json
import os
from pathlib import Path
import sqlite3
import sys


def settings_dir():
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "MapleQuartet"
    return Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "maple-quartet"


class Store:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS checkpoints(character TEXT PRIMARY KEY, build TEXT NOT NULL, value TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS actions(id TEXT PRIMARY KEY, character TEXT NOT NULL,
            kind TEXT NOT NULL, before_value TEXT NOT NULL, expected TEXT NOT NULL, phase TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS messages(session TEXT, sender TEXT, seq INTEGER, digest TEXT,
            PRIMARY KEY(session,sender));
        ''')

    def checkpoint(self, character, build, value):
        old = self.db.execute("SELECT build FROM checkpoints WHERE character=?", (character,)).fetchone()
        if old and old[0] != build:
            raise ValueError("Configured build is immutable for this character; explicit migration required")
        self.db.execute("INSERT OR REPLACE INTO checkpoints VALUES(?,?,?)", (character, build, json.dumps(value)))

    def load(self, character):
        row = self.db.execute("SELECT build,value FROM checkpoints WHERE character=?", (character,)).fetchone()
        return None if row is None else (row[0], json.loads(row[1]))

    def prepare(self, request, character, kind, before, expected):
        if before == expected:
            raise ValueError("Action must have an observable outcome")
        if self.db.execute("SELECT 1 FROM actions WHERE character=? AND phase!='verified'", (character,)).fetchone():
            raise RuntimeError("Reconcile unresolved action before another irreversible request")
        self.db.execute("INSERT INTO actions VALUES(?,?,?,?,?,?)",
                        (request, character, kind, json.dumps(before, sort_keys=True), json.dumps(expected, sort_keys=True), "prepared"))

    def dispatch(self, request, send_once):
        # Commit uncertainty BEFORE sending. A crash at either side never authorizes a resend.
        changed = self.db.execute("UPDATE actions SET phase='uncertain' WHERE id=? AND phase='prepared'", (request,)).rowcount
        if changed != 1:
            raise RuntimeError("Request already attempted or absent; no input sent")
        send_once()

    def reconcile(self, request, observation):
        row = self.db.execute("SELECT expected,phase FROM actions WHERE id=?", (request,)).fetchone()
        if not row:
            raise KeyError(request)
        if row[1] == "prepared":
            raise RuntimeError("Unsent action cannot be verified")
        if json.loads(row[0]) == observation:
            self.db.execute("UPDATE actions SET phase='verified' WHERE id=?", (request,))
            return True
        return False

    def accept_message(self, session, sender, seq, digest):
        row = self.db.execute("SELECT seq,digest FROM messages WHERE session=? AND sender=?", (session,sender)).fetchone()
        if row and seq <= row[0]:
            if seq == row[0] and digest == row[1]:
                return False
            raise ValueError("Stale or conflicting sequence")
        self.db.execute("INSERT OR REPLACE INTO messages VALUES(?,?,?,?)", (session,sender,seq,digest))
        return True

    def close(self):
        self.db.close()
