"""Collect the replies to a single WHOIS, independently for each network and nick."""
from dataclasses import dataclass, field
from datetime import datetime

from .protocol import clean_text


@dataclass(eq=False)
class Whois:
    nick: str
    view: str
    server: str = ""
    details: list[tuple[str, str]] = field(default_factory=list)
    error: str = ""

    def add(self, label, value):
        value = value.strip()
        if value:
            self.details.append((label, value))

    def receive(self, code, params):
        """Return True when this numeric belongs to the pending lookup."""
        if code == "401":
            self.error = "Nick não encontrado."
        elif code == "402":
            self.error = "Servidor não encontrado."
        elif code == "318":
            if not self.details:
                self.error = "A rede não retornou informações sobre esse nick."
        elif len(params) < 3:
            return False
        elif code == "311" and len(params) >= 6:
            self.nick = clean_text(params[1])
            self.add("Usuário", f"{params[2]}@{params[3]}")
            self.add("Nome", params[-1])
        elif code == "312":
            self.add("Servidor", " · ".join(params[2:]))
        elif code == "319":
            self.add("Canais", " ".join(params[2:]))
        elif code == "330":
            self.add("Conta", params[2])
        elif code == "301":
            self.add("Ausente", params[-1])
        elif code == "317":
            try:
                minutes, seconds = divmod(int(params[2]), 60)
                hours, minutes = divmod(minutes, 60)
                self.add("Inativo", f"{hours:02d}h {minutes:02d}min {seconds:02d}s")
                if len(params) > 3 and params[3].isdigit() and int(params[3]) > 0:
                    since = datetime.fromtimestamp(int(params[3]))
                    self.add("Conectado desde", since.strftime("%d/%m/%Y às %H:%M"))
            except (ValueError, OverflowError, OSError):
                pass
        elif code == "671":
            self.add("Conexão", "Segura (TLS)")
        elif code in {"276", "299", "307", "308", "309", "310", "313", "320",
                      "335", "338", "344", "569", "350", "378", "379"}:
            self.add("Info", " ".join(params[2:]))
        else:
            return False
        return True
