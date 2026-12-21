"""Local settings and opt-in SQLite chat history; never store passwords."""
from dataclasses import dataclass, field, asdict
from pathlib import Path
import json
import os
import sqlite3
import uuid
from .protocol import DEFAULT_QUIT, SERVICES, clean_text

ROOT = Path(os.environ.get("XDG_CONFIG_HOME", Path.home()/".config"))/"nexusirc"
DATA = Path(os.environ.get("XDG_DATA_HOME", Path.home()/".local/share"))/"nexusirc"

@dataclass
class Profile:
    name: str = "Minha rede"
    host: str = ""
    port: int = 6697
    tls: bool = True
    nick: str = "NexusUser"
    user: str = "nexus"
    realname: str = "NexusIRC"
    channels: str = ""
    sasl_user: str = ""
    ask_pass: bool = False
    identify_nick: bool = False
    oper_user: str = ""
    auto_oper: bool = False
    reconnect: bool = True
    history: bool = False
    services: dict = field(default_factory=lambda: dict(SERVICES))
    aliases: dict[str, str] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    quit_message: str = DEFAULT_QUIT

def load_profiles():
    try:
        rows = json.loads((ROOT/"profiles.json").read_text())
        return [Profile(**row) for row in rows]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError):
        return []

def save_profiles(profiles):
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = ROOT/"profiles.json"
    temp = ROOT/"profiles.tmp"
    temp.write_text(json.dumps([asdict(p) for p in profiles], indent=2, ensure_ascii=False))
    temp.chmod(0o600)
    temp.replace(path)

class History:
    def __init__(self):
        self.db = None

    def exists(self):
        return self.db is not None or (DATA / "history.sqlite3").exists()

    def file_size(self):
        try:
            return (DATA / "history.sqlite3").stat().st_size
        except OSError:
            return 0

    def connect(self):
        if self.db is None:
            DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
            path = DATA/"history.sqlite3"
            self.db = sqlite3.connect(path)
            self.db.create_function("search_text", 1, lambda text: clean_text(text).casefold())
            path.chmod(0o600)
            self.db.execute("CREATE TABLE IF NOT EXISTS chat (id INTEGER PRIMARY KEY, profile TEXT, target TEXT, stamp TEXT, sender TEXT, body TEXT)")
            self.db.execute("CREATE INDEX IF NOT EXISTS chat_target ON chat(profile,target,id)")
            self.db.execute("CREATE TABLE IF NOT EXISTS archived (profile TEXT PRIMARY KEY, name TEXT NOT NULL)")
        return self.db

    def archive(self, profile):
        """Retain just a display name for saved logs when a profile is removed."""
        if self.exists():
            with self.connect() as db:
                db.execute("INSERT OR REPLACE INTO archived SELECT ?, ? "
                           "WHERE EXISTS (SELECT 1 FROM chat WHERE profile=?)",
                           (profile.id, profile.name, profile.id))

    def archives(self):
        if not self.exists():
            return {}
        return dict(self.connect().execute("SELECT profile, name FROM archived ORDER BY name"))

    def add(self, profile, target, stamp, sender, body):
        db = self.connect()
        db.execute("INSERT INTO chat(profile,target,stamp,sender,body) VALUES (?,?,?,?,?)", (profile,target,stamp,sender,body))
        db.commit()

    def last(self, profile, target, limit=200):
        return self.connect().execute("SELECT substr(stamp,-5),sender,body FROM chat WHERE profile=? AND target=? ORDER BY id DESC LIMIT ?", (profile,target,limit)).fetchall()[::-1]

    def targets(self, profile):
        if not self.exists():
            return []
        return [row[0] for row in self.connect().execute(
            "SELECT DISTINCT target FROM chat WHERE profile=?", (profile,))]

    @staticmethod
    def _filters(profile, target, query, **params):
        return dict(profile=profile, target=target or "", term=(query or "").casefold(), **params)

    def search(self, profile, target, query, limit=100, offset=0):
        if not self.exists():
            return []
        return self.connect().execute("""
            SELECT stamp,target,sender,body FROM chat
            WHERE profile=:profile AND (:target='' OR target=:target)
            AND (:term='' OR instr(search_text(sender || ' ' || body), :term)>0)
            ORDER BY id DESC LIMIT :limit OFFSET :offset
        """, self._filters(profile, target, query, limit=limit, offset=offset)).fetchall()

    def deletion_scope(self, profile, target, query):
        if not self.exists():
            return 0, None
        return self.connect().execute("""
            SELECT count(*), max(id) FROM chat
            WHERE profile=:profile AND (:target='' OR target=:target)
            AND (:term='' OR instr(search_text(sender || ' ' || body), :term)>0)
        """, self._filters(profile, target, query)).fetchone()

    def clear(self, profile, target, query, last_id):
        # Never include messages received while the user was confirming.
        if last_id is None:
            return 0
        with self.connect() as db:
            deleted = db.execute("""
                DELETE FROM chat
                WHERE profile=:profile AND (:target='' OR target=:target)
                AND (:term='' OR instr(search_text(sender || ' ' || body), :term)>0)
                AND id<=:last_id
            """, self._filters(profile, target, query, last_id=last_id)).rowcount
            db.execute("DELETE FROM archived WHERE profile=? AND NOT EXISTS "
                       "(SELECT 1 FROM chat WHERE profile=?)", (profile, profile))
        return deleted

    def compact(self):
        self.connect().execute("VACUUM")

    def close(self):
        if self.db is not None:
            self.db.close()
            self.db = None
