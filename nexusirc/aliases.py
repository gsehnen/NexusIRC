"""Local, single-line shortcuts. Only the user can trigger an expansion."""
import re

from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QMessageBox, QPushButton, QVBoxLayout,
)
from .richtext import color_menu, label_html
from .protocol import SERVICES

RESERVED = set(SERVICES) | set("""
join j part msg notice me query topic w ww whos whois who ctcp clear help mode raw
quit oper pass authenticate sasl znc nick list kick names away back invite privmsg
""".split())
STYLE = {"02": "Negrito", "1d": "Itálico", "1f": "Sublinhado", "0f": "Normal"}


def validate_alias(name, template, services):
    name = name.strip().removeprefix("/").casefold()
    if not re.fullmatch(r"[a-z0-9_-]{1,32}", name):
        raise ValueError("Use um nome como /rir1, sem espaços.")
    if name in RESERVED or name in {x.casefold() for x in services.values()}:
        raise ValueError("Esse nome já é um comando do cliente ou serviço.")
    if not template.strip() or any(c in template for c in "\n\r\0"):
        raise ValueError("Preencha uma única linha de texto ou comando.")
    if template.split()[0].lower() in {"/pass", "/oper", "/authenticate", "/sasl"}:
        raise ValueError("Não salve comandos com senhas nos aliases.")
    return name


def expand_template(template, args, me, channel):
    words = args.split()
    def replace(match):
        token = match.group()
        if token.startswith("\\"):
            return chr(int(token[-2:], 16))
        if token == "$me":
            return me
        if token == "$chan":
            return channel
        i = int(token[1]) - 1
        if token.endswith("-"):
            return " ".join(words[i:])
        return words[i] if i < len(words) else ""
    return re.sub(r"\\x(?:02|03|0[fF]|1[dDfF])|\$(?:me\b|chan\b|[1-9]-?)", replace, template)


def expand_alias(text, aliases, me, channel):
    if not text.startswith("/"):
        return text
    name, _, args = text[1:].partition(" ")
    template = aliases.get(name.casefold())
    if not template:
        return text
    return expand_template(template, args, me, channel)


class AliasDialog(QDialog):
    def __init__(self, parent, profile):
        super().__init__(parent)
        self.setWindowTitle(f"Aliases · {profile.name}")
        self.resize(650, 390)
        self.profile = profile
        self.aliases = dict(profile.aliases)
        layout = QVBoxLayout(self)
        title = QLabel("Aliases da rede")
        title.setObjectName("heading")
        layout.addWidget(title)
        self.empty = QLabel("Crie seu primeiro atalho. Experimente /rir1 com o texto “hahaha!”")
        self.empty.setObjectName("muted")
        layout.addWidget(self.empty)
        self.listing = QListWidget()
        layout.addWidget(self.listing, 1)
        form = QFormLayout()
        layout.addLayout(form)
        self.name = QLineEdit()
        self.name.setPlaceholderText("/rir1")
        self.text = QLineEdit()
        self.text.setPlaceholderText(r"/me \x0304ri muito!\x0f $1-")
        form.addRow("Atalho", self.name)
        form.addRow("Texto ou comando", self.text)
        tools = QHBoxLayout()
        layout.addLayout(tools)
        color = QPushButton("Cor")
        color.setMenu(color_menu(color, lambda i: self.insert(f"03{i:02d}")))
        tools.addWidget(color)
        for code, label in STYLE.items():
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, c=code: self.insert(c))
            tools.addWidget(button)
        for key, code in zip("KBIUO", ("03", "02", "1d", "1f", "0f")):
            QShortcut(QKeySequence("Ctrl+"+key), self.text).activated.connect(lambda c=code: self.insert(c))
        hint = QLabel("Use $me para seu nick, $chan para o canal e $1 ou $1- para argumentos. "
                      "Os aliases ficam em texto simples. Não inclua senhas.")
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        layout.addWidget(hint)
        self.preview = QLabel()
        self.preview.setMinimumHeight(40)
        self.preview.setWordWrap(True)
        layout.addWidget(self.preview)
        self.text.textChanged.connect(self.update_preview)
        row = QHBoxLayout()
        layout.addLayout(row)
        for label, slot in (("Novo", self.new), ("Excluir", self.remove),
                            ("Cancelar", self.reject), ("Salvar aliases", self.save)):
            button = QPushButton(label)
            button.clicked.connect(slot)
            if label == "Salvar aliases":
                button.setObjectName("primary")
            row.addWidget(button)
        self.listing.currentTextChanged.connect(self.select)
        self.listing.addItems(["/"+name for name in sorted(self.aliases)])
        self.listing.setVisible(bool(self.aliases))
        self.empty.setVisible(not self.aliases)
        self.select("")

    def insert(self, code):
        self.text.insert("\\x" + code)
        self.text.setFocus()

    def update_preview(self):
        sample = expand_template(self.text.text(), "amigo", self.profile.nick, "#canal")
        self.preview.setText("<b>Prévia</b> &nbsp; " + label_html(self.preview, sample))

    def select(self, name):
        self.selected = name.lstrip("/")
        self.name.setText(name)
        self.text.setText(self.aliases.get(self.selected, ""))
        self.update_preview()

    def new(self):
        self.listing.setCurrentRow(-1)
        self.select("")
        self.name.setFocus()

    def remove(self):
        if self.selected:
            self.aliases.pop(self.selected, None)
            self.listing.takeItem(self.listing.currentRow())
            self.listing.setVisible(bool(self.aliases))
            self.empty.setVisible(not self.aliases)
        self.new()

    def save(self):
        if self.name.text() or self.text.text():
            try:
                key = validate_alias(self.name.text(), self.text.text(), self.profile.services)
            except ValueError as exc:
                QMessageBox.warning(self, "Alias", str(exc))
                return
            if key != self.selected and key in self.aliases:
                QMessageBox.warning(self, "Alias", "Esse atalho já existe. Selecione-o para editar.")
                return
            if self.selected:
                self.aliases.pop(self.selected, None)
            self.aliases[key] = self.text.text()
        self.accept()
