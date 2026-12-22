"""Channel controls for the UnrealIRCd modes advertised by the network."""
from .protocol import atom


# mode, menu label, ChanServ command
ROLES = (
    ("q", "owner", "OWNER"),
    ("a", "admin", "PROTECT"),
    ("o", "op", "OP"),
    ("h", "halfop", "HALFOP"),
    ("v", "voice", "VOICE"),
)


def update_restrictions(restrictions, flags, snapshot=False):
    """Keep the topic lock and no-kick mode in sync with 324 and MODE."""
    if snapshot:
        restrictions.clear()
    adding = True
    for flag in flags:
        if flag in "+-":
            adding = flag == "+"
        elif flag in "tQ":
            if adding:
                restrictions.add(flag)
            else:
                restrictions.discard(flag)


def can_edit_topic(session, conv):
    own = conv.nicks.get(session.key(session.nick))
    if not session.ready or not own:
        return False
    modes = session.ranks.member_modes(own)
    return "t" not in conv.restrictions or bool(modes.intersection("qaoh"))


def can_manage_bans(session, conv):
    if not session.ready or not conv or not conv.joined:
        return False
    own = conv.nicks.get(session.key(session.nick))
    return bool(own and session.ranks.member_modes(own).intersection("qaoh"))


def member_actions(session, conv, nick, *, services=False):
    """Return available command keys and labels. Services check their own ACLs."""
    own = conv.nicks.get(session.key(session.nick))
    target = conv.nicks.get(session.key(nick))
    if not session.ready or not own or not target:
        return {}
    mine = session.ranks.member_modes(own)
    theirs = session.ranks.member_modes(target)
    operator = bool(mine.intersection("qao"))
    moderator = operator or "h" in mine
    allowed = {"a": "q" in mine, "o": operator, "h": operator, "v": moderator}
    actions = {}
    for mode, label, command in ROLES:
        if mode not in session.ranks.modes:
            continue
        if not services and not allowed.get(mode):
            continue
        remove = mode in theirs
        if services:
            key = ("DE" if remove else "") + command
        else:
            key = ("-" if remove else "+") + mode
        actions[key] = ("Remover " if remove else "Dar ") + label

    if session.key(session.nick) != session.key(nick):
        protected = (("q" in theirs and "q" not in mine)
                     or ("a" in theirs and not mine.intersection("qa"))
                     or (not operator and theirs.intersection("oh")))
        if services or (moderator and not protected and "Q" not in conv.restrictions):
            actions["KICK"] = "Kick…"
            if services:
                actions["BAN"] = "Kickban…"
        if not services and moderator and not protected:
            actions["+b"] = "Ban…"
    return actions


def member_command(channel, nick, action, argument="", service=None):
    channel, nick = atom(channel), atom(nick)
    if service:
        line = f"PRIVMSG {atom(service)} :{action} {channel} {nick}"
        return line + (f" {argument}" if argument else "")
    if action == "KICK":
        return f"KICK {channel} {nick}" + (f" :{argument}" if argument else "")
    target = atom(argument) if action == "+b" else nick
    return f"MODE {channel} {action} {target}"
