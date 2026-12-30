"""Local settings and opt-in SQLite chat history; never store passwords."""
from dataclasses import dataclass, field, asdict
from pathlib import Path
import json
import os
import sqlite3
import uuid
from .protocol import DEFAULT_QUIT, PREVIOUS_QUIT, SERVICES, clean_text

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
    trusted_certificate: dict = field(default_factory=dict)
    auto_connect: bool = False
    favorites: list[str] = field(default_factory=list)
    event_filters: dict = field(default_factory=dict)
    ignored: list[str] = field(default_factory=list)
    saved_pass: bool = False


def export_profiles(profiles, destination):
    """Allowlist only connection settings. Exported profiles always start offline."""
    keys = ("name", "host", "port", "tls", "nick", "user", "realname", "reconnect", "favorites")
    rows = []
    for profile in profiles:
        row = {key: getattr(profile, key) for key in keys}
        channels = profile.channels.replace(",", " ").split()
        row["channels"] = ", ".join(ch for ch in channels if ch.startswith(("#", "&", "+", "!")))
        rows.append(row)
    # Create a new, private file. Never overwrite profiles.json or an existing backup.
    with open(destination, "x", encoding="utf-8",
            opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
        json.dump(rows, stream, ensure_ascii=False, indent=2)

def first_profile():
    """Seed only a clean installation. An intentionally empty profile list is final."""
    if (any((ROOT / name).exists() for name in ("profiles.json", "profiles.tmp", "updates.ini", "alerts.ini"))
            or (DATA / "history.sqlite3").exists()):
        return None
    profile = Profile(name="Virtualife", host="overlord.virtualife.com.br", port=6697,
                      tls=True, nick="Nexus" + uuid.uuid4().hex[:4], channels="#nexusirc")
    save_profiles([profile])
    return profile

def load_profiles():
    try:
        rows = json.loads((ROOT/"profiles.json").read_text())
        profiles = [Profile(**row) for row in rows]
        for profile in profiles:
            if profile.quit_message == PREVIOUS_QUIT:
                profile.quit_message = DEFAULT_QUIT
        return profiles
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
            if "kind" not in {row[1] for row in self.db.execute("PRAGMA table_info(chat)")}:
                self.db.execute("ALTER TABLE chat ADD COLUMN kind TEXT NOT NULL DEFAULT ''")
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

    def add(self, profile, target, stamp, sender, body, kind=""):
        db = self.connect()
        db.execute("INSERT INTO chat(profile,target,stamp,sender,body,kind) VALUES (?,?,?,?,?,?)", (profile,target,stamp,sender,body,kind))
        db.commit()

    def last(self, profile, target, limit=200):
        return self.connect().execute("SELECT stamp,sender,body FROM chat WHERE profile=? AND target=? ORDER BY id DESC LIMIT ?", (profile,target,limit)).fetchall()[::-1]

    def moderation(self, profile, target):
        if not self.exists():
            return []
        return [f"{stamp} · {body}" for stamp, body in self.connect().execute(
            "SELECT stamp,body FROM chat WHERE profile=? AND target=? AND kind='moderation' ORDER BY id DESC",
            (profile, target))]

    def observed(self, profile, nick, ranks, key):
        if self.exists():
            for stamp, target, sender, body in self.connect().execute(
                    "SELECT stamp,target,sender,body FROM chat WHERE profile=? ORDER BY id DESC", (profile,)):
                if key(ranks.split(sender)[1]) == key(nick):
                    return f"{stamp} · {target} · {body}"
                if sender == "•" and any(
                        key(body).startswith(key(nick) + verb) for verb in (" entrou", " saiu", " desconectou")):
                    return f"{stamp} · {target} · {body}"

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
