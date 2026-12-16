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
          CREATE TABLE IF NOT EXISTS action_steps(action TEXT, step TEXT, phase TEXT NOT NULL,
            PRIMARY KEY(action,step));
          CREATE TABLE IF NOT EXISTS chat_drafts(character TEXT PRIMARY KEY, text TEXT NOT NULL, phase TEXT NOT NULL);
        ''')
        if 'metadata' not in {r[1] for r in self.db.execute('PRAGMA table_info(actions)')}:
            self.db.execute("ALTER TABLE actions ADD COLUMN metadata TEXT NOT NULL DEFAULT '{}'")

    def checkpoint(self, character, build, value):
        old = self.db.execute("SELECT build FROM checkpoints WHERE character=?", (character,)).fetchone()
        if old and old[0] != build:
            raise ValueError("Configured build is immutable for this character; explicit migration required")
        self.db.execute("INSERT OR REPLACE INTO checkpoints VALUES(?,?,?)", (character, build, json.dumps(value)))

    def chat_draft(self,character):
        row=self.db.execute('SELECT text,phase FROM chat_drafts WHERE character=?',(character,)).fetchone()
        return None if row is None else dict(text=row[0],phase=row[1])

    def prepare_chat(self,character,text):
        self.db.execute("INSERT INTO chat_drafts VALUES(?,?,'typing')",(character,text))

    def submit_chat(self,character):
        if self.db.execute("UPDATE chat_drafts SET phase='uncertain' WHERE character=? AND phase='typing'",(character,)).rowcount!=1:
            raise RuntimeError('Chat submission already attempted or not prepared')

    def clear_chat(self,character):
        self.db.execute('DELETE FROM chat_drafts WHERE character=?',(character,))

    def load(self, character):
        row = self.db.execute("SELECT build,value FROM checkpoints WHERE character=?", (character,)).fetchone()
        return None if row is None else (row[0], json.loads(row[1]))

    def prepare(self, request, character, kind, before, expected,metadata=None):
        if before == expected:
            raise ValueError("Action must have an observable outcome")
        if self.db.execute("SELECT 1 FROM actions WHERE character=? AND phase NOT IN ('verified','cancelled')", (character,)).fetchone():
            raise RuntimeError("Reconcile unresolved action before another irreversible request")
        self.db.execute("INSERT INTO actions(id,character,kind,before_value,expected,phase,metadata) VALUES(?,?,?,?,?,?,?)",
                        (request, character, kind, json.dumps(before, sort_keys=True), json.dumps(expected, sort_keys=True), "prepared",json.dumps(metadata or {},sort_keys=True)))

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

    def dispatch_step(self,request,step,send_once):
        row=self.db.execute("SELECT phase FROM actions WHERE id=?",(request,)).fetchone()
        if row is None or row[0]!='uncertain':
            raise RuntimeError('Action must be pending before an additional verified step')
        # A sale request can either complete immediately for a one-item stack or
        # open a quantity window. Only the latter can authorize this distinct
        # confirmation step, after fresh unchanged-inventory/dialog readback.
        self.db.execute("INSERT INTO action_steps VALUES(?,?,'uncertain')",(request,step))
        send_once()

    def pending(self,character):
        rows=self.db.execute("SELECT id,kind,before_value,expected,phase,metadata FROM actions WHERE character=? AND phase NOT IN ('verified','cancelled')",(character,)).fetchall()
        return [dict(id=r[0],kind=r[1],before=json.loads(r[2]),expected=json.loads(r[3]),phase=r[4],metadata=json.loads(r[5])) for r in rows]

    def cancel_prepared(self,request):
        if self.db.execute("UPDATE actions SET phase='cancelled' WHERE id=? AND phase='prepared'",(request,)).rowcount!=1:
            raise RuntimeError('An attempted action cannot be cancelled as unsent')

    def step_attempted(self,request,step):
        return self.db.execute('SELECT 1 FROM action_steps WHERE action=? AND step=?',(request,step)).fetchone() is not None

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
