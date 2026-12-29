"""IRC wire helpers, independent of Qt."""
from dataclasses import dataclass, field
import re
import time
from .formatting import TOKEN

PREVIOUS_QUIT = "Valeu pelo papo! Até a próxima. • NexusIRC"
DEFAULT_QUIT = (
    "\x035 \x0f\x02Nexus\x02IRC | \x02Open Source\x02 IRC Client for \x02Linux\x02"
    " | Built with Python | https://\x02nexusirc\x02.gsehnen.com.br"
    " | https://\x02github.com\x02/gsehnen/NexusIRC\x0f"
)

@dataclass(frozen=True)
class Message:
    command: str
    params: tuple[str, ...] = ()
    prefix: str = ""
    tags: dict[str, str] = field(default_factory=dict)

    raw: str = field(default="", compare=False, repr=False)

    @property
    def nick(self):
        return self.prefix.split("!", 1)[0].split("@", 1)[0]

def parse(line: str) -> Message:
    line = line.rstrip("\r\n")
    original = line
    tags, prefix = {}, ""
    if line.startswith("@"):
        raw, _, line = line.partition(" ")
        for item in raw[1:].split(";"):
            k, _, v = item.partition("=")
            escapes = {":": ";", "s": " ", "r": "\r", "n": "\n", "\\": "\\"}
            tags[k] = re.sub(r"\\(.)", lambda m: escapes.get(m[1], m[1]), v)
    line = line.lstrip()
    if line.startswith(":"):
        prefix, _, line = line[1:].partition(" ")
    head, sep, trailing = line.partition(" :")
    parts = head.split()
    if not parts:
        raise ValueError("Mensagem IRC sem comando")
    if sep:
        parts.append(trailing)
    return Message(parts[0].upper(), tuple(parts[1:]), prefix, tags, original)

def pack(line: str) -> bytes:
    if not line.strip() or any(c in line for c in "\r\n\0"):
        raise ValueError("Comando vazio ou com caracteres inválidos.")
    data = line.encode("utf-8") + b"\r\n"
    if len(data) > 512:
        raise ValueError("Limite de 512 bytes por linha IRC; reduza a mensagem.")
    return data

def fold(value: str, mapping="rfc1459") -> str:
    result = value.translate(str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz"))
    if mapping == "rfc1459":
        return result.translate(str.maketrans("[]\\^", "{}|~"))
    if mapping == "strict-rfc1459":
        return result.translate(str.maketrans("[]\\", "{}|"))
    return result

def atom(value: str) -> str:
    if not value or any(c.isspace() or c in ":\0" for c in value):
        raise ValueError("Parâmetro IRC inválido.")
    return value

def clean_text(text: str) -> str:
    return TOKEN.sub("", text)

_SNOTICE = re.compile(
    r"(?:\*\*\*\s+(?:Notice\s+--|\[(?:oper|ircop)\b)|"
    r"(?:\*\*\*\s+)?[\w-]+\.[\w-]+\s+\[(?:info|warn|error|fatal|advice|debug)\])",
    re.IGNORECASE,
)

def is_oper_notice(message, *, oper=False):
    """Recognize IRCv3 operator notices and server-originated snomask messages."""
    if message.command != "NOTICE" or len(message.params) < 2:
        return False
    if "draft/oper" in message.tags:
        return True
    if "!" in message.prefix or "@" in message.prefix:
        return False
    body = clean_text(message.params[1]).lstrip()
    if "unrealircd.org/json-log" in message.tags or _SNOTICE.match(body):
        return True
    # UnrealIRCd can omit the subsystem and event name for an operator.
    return oper and body.lower().startswith(("[info] ", "[warn] ", "[error] ", "[fatal] ", "[advice] ", "[debug] "))

def mentions(text, nick, mapping="rfc1459"):
    """Match a whole IRC nickname, also inside formatted messages."""
    word = r"[\w\[\]\\{}|^\x60~-]"
    return bool(nick and re.search(rf"(?<!{word}){re.escape(fold(nick, mapping))}(?!{word})",
                                   fold(clean_text(text), mapping)))

CTCP_COMMANDS = ("PING", "TIME", "VERSION", "CLIENTINFO")

def ctcp_request(nick, command):
    verb = command.upper()
    if verb not in CTCP_COMMANDS or nick.startswith(("#", "&", "+", "!", "$")) or "," in nick:
        raise ValueError("Use /ctcp nick seguido de PING, TIME, VERSION ou CLIENTINFO.")
    payload = f" {time.time_ns() // 1_000_000}" if verb == "PING" else ""
    return f"PRIVMSG {atom(nick)} :\x01{verb}{payload}\x01"

def ctcp_message(body, reply):
    if not (body.startswith("\x01") and body.endswith("\x01")):
        return None
    verb, _, value = body[1:-1].partition(" ")
    verb = verb.upper()
    if verb not in CTCP_COMMANDS:
        return None
    if reply and verb == "PING" and re.fullmatch("[0-9]{13}", value):
        elapsed = time.time_ns() // 1_000_000 - int(value)
        if 0 <= elapsed <= 300_000:
            value = f"{elapsed} ms"
    label = "Resposta" if reply else "Solicitação"
    return f"{label} CTCP {verb}" + (f" · {value}" if value else "")

SERVICES = {"ns":"NickServ", "cs":"ChanServ", "ms":"MemoServ", "bs":"BotServ",
            "hs":"HostServ", "os":"OperServ", "gs":"Global"}

@dataclass
class ChannelModes:
    """Member ranks and mode arguments advertised in RPL_ISUPPORT (005)."""
    modes: str = "qaohv"
    prefixes: str = "~&@%+"
    groups: tuple[str, ...] = ("beI", "k", "l", "imnpst")

    def configure(self, token):
        if token.startswith("PREFIX=("):
            modes, _, symbols = token[8:].partition(")")
            if modes and len(modes) == len(symbols):
                self.modes, self.prefixes = modes, symbols
        elif token.startswith("CHANMODES="):
            groups = tuple(token[10:].split(","))
            if len(groups) == 4:
                self.groups = groups

    def split(self, entry):
        nick = entry.lstrip(self.prefixes)
        symbols = entry[:len(entry)-len(nick)]
        prefix = next((p for p in self.prefixes if p in symbols), "")
        return prefix, nick

    def mode(self, prefix):
        return self.modes[self.prefixes.index(prefix)] if prefix else ""

    def member_modes(self, entry):
        symbols = entry[:len(entry) - len(entry.lstrip(self.prefixes))]
        return {self.mode(p) for p in symbols}

    def operations(self, flags, args):
        adding = True
        params = iter(args)
        for mode in flags:
            if mode in "+-":
                adding = mode == "+"
                continue
            takes_arg = mode in self.modes + self.groups[0] + self.groups[1] or (adding and mode in self.groups[2])
            value = next(params, None) if takes_arg else None
            yield mode, adding, value

    def changes(self, flags, args):
        for mode, adding, value in self.operations(flags, args):
            if mode in self.modes and value:
                yield value, self.prefixes[self.modes.index(mode)], adding

    def describe(self, actor, channel, flags, args):
        roles = {"q": "owner", "a": "admin", "o": "op", "h": "halfop", "v": "voice"}
        for mode, adding, value in self.operations(flags, args):
            verb = "aplicou" if adding else "removeu"
            flag = ("+" if adding else "-") + mode
            if mode in self.modes and value:
                role = f" ({roles[mode]})" if mode in roles else ""
                yield f"{actor} {verb} o modo {flag}{role} em {value}"
            elif mode == "b" and value:
                yield f"{actor} {verb} o ban {flag} em {value}"
            else:
                detail = f" · {value}" if value and mode != "k" else ""
                yield f"{actor} {verb} o modo {flag} no canal {channel}{detail}"

    def update(self, entry, prefix, adding):
        _, nick = self.split(entry)
        symbols = set(entry[:len(entry)-len(nick)])
        if adding:
            symbols.add(prefix)
        else:
            symbols.discard(prefix)
        return "".join(p for p in self.prefixes if p in symbols) + nick

def command_line(text: str, target: str = "", services=None, *, chantypes="#&+!", prefixes="~&@%+",
                 quit_message=DEFAULT_QUIT) -> tuple[str, str | None]:
    """Return wire command and target for local chat echo, if applicable."""
    services = services or SERVICES
    if not text.startswith("/"):
        return f"PRIVMSG {atom(target)} :{text}", target
    cmd, _, rest = text[1:].partition(" ")
    verb = cmd.lower()
    if verb in services:
        return f"PRIVMSG {atom(services[verb])} :{rest or 'HELP'}", None
    for alias, service in services.items():
        if verb == service.lower():
            return f"PRIVMSG {atom(service)} :{rest or 'HELP'}", None
    if verb in ("whois", "whos", "w", "ww"):
        args = rest.split()
        if not args and target and target[0] not in chantypes:
            args = [target]
        if not args or len(args) > (1 if verb == "ww" else 2):
            raise ValueError("Informe um nick, como em /whois amigo.")
        args[-1] = atom(args[-1].lstrip(prefixes))
        if verb == "ww":
            args.append(args[0])
        return "WHOIS " + " ".join(args), None
    if verb == "ctcp":
        nick, _, command = rest.strip().partition(" ")
        return ctcp_request(nick.lstrip(prefixes), command.strip()), None
    if verb in ("msg", "notice"):
        dest, _, body = rest.partition(" ")
        if not body:
            raise ValueError("Informe o destino e uma mensagem.")
        return f"{'PRIVMSG' if verb == 'msg' else 'NOTICE'} {atom(dest)} :{body}", dest
    if verb == "me":
        return f"PRIVMSG {atom(target)} :\x01ACTION {rest}\x01", target
    if verb in ("j", "join"):
        if not rest:
            raise ValueError("Informe um canal.")
        return f"JOIN {rest}", None
    if verb == "part":
        if not rest or not rest.startswith(("#", "&", "+", "!")):
            return f"PART {atom(target)}" + (f" :{rest}" if rest else ""), None
        channel, _, reason = rest.partition(" ")
        return f"PART {atom(channel)}" + (f" :{reason}" if reason else ""), None
    if verb == "topic":
        return f"TOPIC {atom(target)}" + (f" :{rest}" if rest else ""), None
    if verb == "quit":
        return f"QUIT :{rest.strip() or quit_message or DEFAULT_QUIT}", None
    if verb == "raw":
        return rest, None
    # Commands such as MODE, LIST, OPER, ZNC pass through.
    return cmd.upper() + (" " + rest if rest else ""), None
