"""NexusIRC Qt desktop UI."""
import re
import sqlite3
import sys
import time
from dataclasses import dataclass, field, replace
from collections import deque
from datetime import datetime
from html import escape
from itertools import count
from urllib.parse import quote
from PySide6.QtCore import Qt, QObject, Signal, QTimer, QStringListModel, QUrl, QEvent, QSettings
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QTextCursor, QIcon, QPixmap, QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QVBoxLayout, QHBoxLayout, QSplitter,
    QLabel, QPushButton, QTreeWidgetItem, QListWidget, QLineEdit, QTextBrowser,
    QDialog, QFormLayout, QDialogButtonBox, QSpinBox, QCheckBox, QComboBox, QMessageBox,
    QInputDialog, QMenu, QSystemTrayIcon, QCompleter, QListWidgetItem, QFileDialog, QScrollArea
)
from . import __version__
from . import config
from .directory import ChannelDirectory
from .conversation import MODE_LABELS, calendar_label, confirm_link, mask_preview, searchable
from .config import Profile, History, first_profile, load_profiles, save_profiles, export_profiles
from .network import IRCConnection, certificate_for, fingerprint
from .sharing import client_message, system_message
from .tools import (alerts_menu, alert_allowed, NetworkList, MentionsDialog, BansDialog,
                    update_list, valid_word)
from .protocol import ChannelModes, command_line, clean_text, fold, atom, pack, SERVICES, DEFAULT_QUIT
from .catalog import OPER_CATALOG, classify
from .protocol import parse, CTCP_COMMANDS, ctcp_message, ctcp_request, is_oper_notice, mentions
from .channel import can_edit_topic, can_manage_bans, member_actions, member_command, update_restrictions
from .aliases import AliasDialog, expand_alias
from .logs import LogsDialog
from .theme import DARK, LIGHT, nick_style
from .formatting import PALETTE, TOKEN, render as render_formatting
from .richtext import color_menu, IrcLineEdit, TopicDialog, label_html, web_links, web_url, conversation_links
from .icons import ICON, TOOLBAR_ICON_SIZE, app_icon, symbol, menu_icons, update_dock
from .sidebar import ConversationTree, ConversationGroup, GENERAL, BOTS, CHANNELS, PRIVATE, GROUPS, UNREAD_ROLE
from .auth import KeyringError, OperSettings, forget_profile, secret, secret_id
from .replies import reply_text
from .whois import Whois
from .updates import UpdatesDialog

SOURCE_IDS = count(1)
PLAYBACK_END = "Você parou aqui · fim do histórico"
ROLE = Qt.ItemDataRole.UserRole
STATUS = "• Servidor"
ALERTS = "• Avisos"
OPER_STATUS = "• IRCop"
HELP = "• Ajuda da rede"
WHOIS = "WHOIS · "
CHAN = "#&+!"

def informational(name):
    return name in (STATUS, ALERTS, OPER_STATUS, HELP) or name.startswith(WHOIS)


def message_time(message):
    stamp = message.tags.get("time")
    if stamp:
        try:
            return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().strftime("%d/%m/%Y %H:%M")
        except (ValueError, OverflowError, OSError):
            pass
    return None


def topic_info(setter, stamp):
    author = clean_text(setter).split("!", 1)[0].split("@", 1)[0]
    label = f"Tópico definido por {author}" if author else "Tópico definido"
    return f"{label} · {stamp}" if stamp else label


def topic_time(value):
    """333 carries the time the topic was set, distinct from the reply's own time."""
    try:
        seconds = int(value)
        if seconds > 0:
            return datetime.fromtimestamp(seconds).strftime("%d/%m/%Y %H:%M")
    except (ValueError, OverflowError, OSError):
        pass
    return None


def with_reason(session, nick, event, params):
    """Keep the server's original reason and IRC formatting, including for services."""
    reason = " ".join(params)
    if not clean_text(reason).strip() or session.ignores(nick):
        return event
    return f"{event} · {reason}"


class Bridge(QObject):
    message = Signal(str, object, object)
    status = Signal(str, object, str, bool)
    certificate = Signal(str, object, str, object)

@dataclass
class Conversation:
    name: str
    item: object
    rows: deque = field(default_factory=lambda: deque(maxlen=600))
    nicks: dict = field(default_factory=dict)
    topic: str = ""
    draft: str = ""
    private_origin: str = ""
    reply: tuple = ()
    hosts: dict = field(default_factory=dict)
    modes: set = field(default_factory=set)
    last_day: str = ""
    links: dict = field(default_factory=dict)
    ids: dict = field(default_factory=dict)
    playback_counts: list = field(default_factory=lambda: [0, 0, 0, None])
    topic_info: str = ""
    sources: dict = field(default_factory=dict)
    unread: int = 0
    names_pending: bool = False
    show_join_summary: bool = False
    mentioned: bool = False
    attention: int = 0
    joined: bool = False
    topic_known: bool = False
    restrictions: set = field(default_factory=lambda: {"t"})

    def leave(self):
        self.joined = False
        self.hosts.clear()
        self.modes.clear()
        self.playback_counts = [0, 0, 0, None]
        self.nicks.clear()
        self.names_pending = False
        self.show_join_summary = False
        self.topic_known = False
        self.topic = ""
        self.topic_info = ""
        self.restrictions = {"t"}

@dataclass
class Session:
    profile: Profile
    item: object
    convs: dict = field(default_factory=dict)
    groups: dict = field(default_factory=dict)
    client: object = None
    token: object = None
    nick: str = ""
    ready: bool = False
    oper: bool = False
    away: str = ""
    away_pending: object = None
    announcement: object = None
    seen: dict = field(default_factory=dict)
    moderation: dict = field(default_factory=dict)
    muted: dict = field(default_factory=dict)
    mapping: str = "rfc1459"
    chantypes: str = CHAN
    ranks: ChannelModes = field(default_factory=ChannelModes)
    whois: list[Whois] = field(default_factory=list)
    logs: deque = field(default_factory=lambda: deque(maxlen=2000))
    playback: dict = field(default_factory=dict)
    legacy_playback: set = field(default_factory=set)
    timed_playback: dict = field(default_factory=dict)
    registered_at: float = 0
    incoming: object = None
    departed: set[str] = field(default_factory=set)

    def running(self):
        return bool(self.ready or (self.client and self.client.thread and self.client.thread.is_alive()
                                   and not self.client.stop_event.is_set()))

    def key(self, name):
        return fold(name,self.mapping)

    def is_channel(self, name):
        return name.startswith(tuple(self.chantypes))

    def is_service(self, name):
        return name.startswith("*") or self.key(name) in {self.key(bot) for bot in self.profile.services.values()}

    def ignores(self, nick):
        return self.key(nick) != self.key(self.nick) and any(self.key(nick) == self.key(n) for n in self.profile.ignored)

    def group_for(self, name):
        if name in (ALERTS, OPER_STATUS, HELP):
            return GENERAL
        if self.is_channel(name):
            return CHANNELS
        if self.is_service(name):
            return BOTS
        return PRIVATE

def button(label, slot, primary=False):
    b = QPushButton(label)
    if primary: b.setObjectName("primary")
    b.clicked.connect(slot)
    return b

def muted(text):
    lab = QLabel(text)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setObjectName("muted")
    lab.setWordWrap(True)
    return lab


def store_server_password(profile, password):
    if not profile.tls:
        raise ValueError("Senhas exigem TLS.")
    pack("PASS :" + password)
    secret(profile, "pass", password)
    profile.saved_pass = True
    profile.ask_pass = False


class ProfileDialog(QDialog):
    def __init__(self, parent=None, profile=None):
        super().__init__(parent)
        self.setWindowTitle("Configuração de rede")
        self.resize(620, min(750, self.screen().availableGeometry().height() - 80))
        self.old = profile or Profile()
        p = self.old
        layout = QVBoxLayout(self)
        heading=QLabel("Editar perfil" if profile else "Nova rede"); heading.setObjectName("heading"); layout.addWidget(heading)
        layout.addWidget(muted("Salve o perfil e use Conectar. As alterações de conexão valem a partir da próxima conexão."))
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        fields = QWidget()
        scroll.setWidget(fields)
        layout.addWidget(scroll)
        form = QFormLayout(fields)
        form.setContentsMargins(0, 4, 8, 4)
        self.fields = {}
        for key, label in [("name","Nome da rede"),("host","Host"),("nick","Nickname"),("user","Ident / usuário"),
                           ("realname","Nome real"),("channels","Canais ao conectar"),("sasl_user","Conta SASL"),
                           ("quit_message","Mensagem de saída")]:
            editor = IrcLineEdit if key == "quit_message" else QLineEdit
            e = editor(str(getattr(p,key))); form.addRow(label,e); self.fields[key]=e
            if key == "nick":
                self.nick_password = QLineEdit()
                self.nick_password.setEchoMode(QLineEdit.EchoMode.Password)
                self.nick_password.setPlaceholderText("Deixe em branco para manter" if p.identify_nick else "Opcional · salvar no chaveiro e identificar ao conectar")
                form.addRow("Senha do NickServ", self.nick_password)
                self.forget_nick = QCheckBox("Apagar senha do NickServ")
                self.forget_nick.toggled.connect(self.nick_password.setDisabled)
                if p.identify_nick:
                    form.addRow(self.forget_nick)
        self.fields["host"].setPlaceholderText("irc.exemplo.net")
        self.fields["channels"].setPlaceholderText("#linux, #brasil")
        if p.quit_message == DEFAULT_QUIT:
            self.fields["quit_message"].clear()
        self.fields["quit_message"].setPlaceholderText(clean_text(DEFAULT_QUIT).strip())
        self.fields["quit_message"].setToolTip("Mensagem pública de QUIT. Deixe em branco para usar a despedida padrão.")
        self.port=QSpinBox(); self.port.setRange(1,65535); self.port.setValue(p.port); form.addRow("Porta",self.port)
        self.tls=QCheckBox("Conectar com TLS e validar certificado"); self.tls.setChecked(p.tls); form.addRow("Segurança",self.tls)
        self.forget_certificate = QCheckBox("Esquecer certificado autoassinado desta rede")
        if p.trusted_certificate:
            form.addRow(self.forget_certificate)
            try:
                self.forget_certificate.setToolTip("SHA-256\n" + fingerprint(p.trusted_certificate["pem"]))
            except (KeyError, TypeError, ValueError):
                self.forget_certificate.setToolTip("Certificado inválido")
        self.server_password = QLineEdit()
        self.server_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.server_password.setPlaceholderText("Deixe em branco para manter a senha salva" if p.saved_pass
                                                else "Senha ou usuário/rede:senha · salvar no chaveiro")
        form.addRow("Senha PASS / ZNC", self.server_password)
        self.forget_pass = QCheckBox("Apagar senha PASS / ZNC")
        if p.saved_pass:
            form.addRow(self.forget_pass)
        self.forget_pass.toggled.connect(self.server_password.setDisabled)
        self.ask_pass = QCheckBox("Pedir senha PASS / ZNC ao conectar")
        self.ask_pass.setChecked(p.ask_pass and not p.saved_pass)
        form.addRow(self.ask_pass)
        self.server_password.textChanged.connect(self.update_pass_options)
        self.forget_pass.toggled.connect(self.update_pass_options)
        self.update_pass_options()
        self.auto_connect = QCheckBox("Conectar a esta rede ao abrir o NexusIRC")
        self.auto_connect.setChecked(p.auto_connect)
        form.addRow(self.auto_connect)
        self.reconnect=QCheckBox("Reconectar automaticamente"); self.reconnect.setChecked(p.reconnect); form.addRow(self.reconnect)
        self.history=QCheckBox("Guardar logs de canais e privados neste computador"); self.history.setChecked(p.history); form.addRow(self.history)
        box=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        box.button(QDialogButtonBox.StandardButton.Save).setText("Salvar")
        box.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        box.accepted.connect(self.validate); box.rejected.connect(self.reject); layout.addWidget(box)
        self.result_profile=None

    def update_pass_options(self):
        saved = self.old.saved_pass or bool(self.server_password.text())
        self.ask_pass.setVisible(self.forget_pass.isChecked() or not saved)

    def validate(self):
        values={k:e.text().strip() for k,e in self.fields.items()}
        password = "" if self.forget_pass.isChecked() else self.server_password.text()
        ask_pass = not self.ask_pass.isHidden() and self.ask_pass.isChecked()
        try:
            for k in ("name","host","nick","user"):
                if not values[k]: raise ValueError(f"Preencha {k}.")
            atom(values["nick"]); atom(values["user"])
            if any(c.isspace() for c in values["host"]): raise ValueError("Host inválido.")
            if not self.tls.isChecked() and (ask_pass or password or values["sasl_user"] or self.nick_password.text()):
                raise ValueError("Senhas exigem TLS.")
            values["quit_message"] = values["quit_message"] or DEFAULT_QUIT
            for line in [f"NICK {values['nick']}",f"USER {values['user']} 0 * :{values['realname']}",
                         f"QUIT :{values['quit_message']}"]:
                pack(line)
            p=replace(self.old,**values,ask_pass=ask_pass,port=self.port.value(),tls=self.tls.isChecked(),reconnect=self.reconnect.isChecked(),history=self.history.isChecked())
            p.auto_connect = self.auto_connect.isChecked()
            if (self.forget_certificate.isChecked() or not p.tls or
                    (p.host.lower(), p.port) != (self.old.host.lower(), self.old.port)):
                p.trusted_certificate = {}
            if self.nick_password.text() and not self.forget_nick.isChecked():
                pack(f"PRIVMSG {atom(p.services['ns'])} :IDENTIFY {self.nick_password.text()}")
            if self.forget_pass.isChecked():
                secret(self.old, "pass", "")
                p.saved_pass = False
            elif password:
                store_server_password(p, password)
            elif not p.tls or secret_id(self.old, "pass") != secret_id(p, "pass"):
                p.saved_pass = False
            if self.forget_nick.isChecked():
                secret(self.old, "nick", "")
                p.identify_nick = False
            elif self.nick_password.text():
                secret(p, "nick", self.nick_password.text())
                p.identify_nick = True
            elif not p.tls or secret_id(self.old, "nick") != secret_id(p, "nick"):
                p.identify_nick = False
            if not p.tls or secret_id(self.old, "oper") != secret_id(p, "oper"):
                p.auto_oper = False
        except (ValueError, KeyringError) as exc:
            QMessageBox.warning(self,"Configuração",str(exc)); return
        self.result_profile=p
        self.accept()

class CredentialsDialog(QDialog):
    def __init__(self, parent, profile, ask_pass):
        super().__init__(parent)
        self.setWindowTitle(f"Conectar a {profile.name}")
        self.setMinimumWidth(420)
        form = QFormLayout(self)
        form.addRow(muted(f"{profile.host}:{profile.port}"))
        self.password = QLineEdit()
        self.sasl = QLineEdit()
        for field in (self.password, self.sasl):
            field.setEchoMode(QLineEdit.EchoMode.Password)
        if ask_pass:
            self.password.setPlaceholderText("Senha ou usuário/rede:senha")
            form.addRow("PASS / ZNC", self.password)
            self.remember_pass = QCheckBox("Salvar PASS / ZNC no chaveiro do sistema")
            form.addRow(self.remember_pass)
        if profile.sasl_user:
            form.addRow(f"SASL ({profile.sasl_user})", self.sasl)
            form.addRow(muted("A senha SASL será usada apenas nesta sessão."))
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        connect = box.button(QDialogButtonBox.StandardButton.Ok)
        connect.setText("Conectar")
        connect.setIcon(symbol("power", parent.dark))
        box.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)


class CommandDialog(QDialog):
    def __init__(self, parent, session, channel="", action="", nick=""):
        super().__init__(parent)
        self.session = session
        self.channel = channel if session.is_channel(channel) else ""
        self.nick = nick
        self.catalog = OPER_CATALOG
        if not session.oper:
            group = next(iter(OPER_CATALOG))
            self.catalog = {group: [entry for entry in OPER_CATALOG[group]
                                   if entry[0] not in ("DEOPER", "Snomask U6")]}
        self.setWindowTitle("Ferramentas IRCop · UnrealIRCd")
        self.resize(660, 370)
        layout=QVBoxLayout(self)
        title=QLabel(self.windowTitle()); title.setObjectName("heading"); layout.addWidget(title)
        layout.addWidget(muted("A disponibilidade é definida pelo servidor. Use HELP para descobrir comandos e permissões reais."))
        form=QFormLayout(); layout.addLayout(form)
        self.group=QComboBox()
        for key in self.catalog:
            self.group.addItem(key, key)
        form.addRow("Categoria", self.group)
        self.command=QComboBox(); form.addRow("Comando",self.command)
        self.input=QLineEdit(); form.addRow("Comando completo",self.input)
        self.syntax=muted(""); layout.addWidget(self.syntax)
        self.confirm=QCheckBox("Confirmo que revisei os parâmetros e tenho autorização para executar esta ação.")
        layout.addWidget(self.confirm)
        layout.addStretch()
        actions=QHBoxLayout()
        actions.addWidget(button("Cancelar",self.reject))
        self.go=button("Enviar comando",self.execute,True); actions.addWidget(self.go)
        layout.addLayout(actions)
        self.group.currentIndexChanged.connect(self.populate)
        self.command.currentIndexChanged.connect(self.select)
        self.populate()

        if action:
            for group, entries in self.catalog.items():
                if any(entry[0] == action for entry in entries):
                    self.group.setCurrentText(group)
                    self.command.setCurrentText(action)
                    break

    def populate(self,*_):
        self.command.clear()
        for entry in self.catalog[self.group.currentData()]:
            self.command.addItem(entry[0],entry)
        self.command.addItem("Comando personalizado",("Personalizado","",True,True))
        self.select()

    def select(self,*_):
        entry=self.command.currentData()
        if not entry: return
        _,syntax,secret,impact=entry
        syntax=syntax.replace("<canal>",self.channel or "<canal>").replace("<meu_nick>",self.session.nick)
        syntax = syntax.replace("<nick>", self.nick or "<nick>")
        if self.nick and entry[0] in ("GLINE", "KLINE", "SHUN"):
            syntax = syntax.replace("<user@host>", self.nick)
        self.syntax.setTextFormat(Qt.TextFormat.PlainText)
        self.syntax.setText("Sintaxe sugerida: "+(syntax or "consulte HELP")+". Substitua <...> e remova os opcionais [ ... ].")
        self.input.setEchoMode(QLineEdit.EchoMode.Password if secret else QLineEdit.EchoMode.Normal)
        # Password templates would obscure the usage; show only the hint, not the template.
        self.input.setText("" if secret or (not self.nick and ("<" in syntax or "[" in syntax)) else syntax)
        self.input.setPlaceholderText("" if secret else syntax)
        self.confirm.setChecked(False)
        self.confirm.setVisible(True)

    def execute(self):
        raw=self.input.text().strip()
        if not raw:
            QMessageBox.warning(self,"Comando","Informe o comando completo."); return
        if "<" in raw and ">" in raw:
            QMessageBox.warning(self,"Comando","Substitua os parâmetros de exemplo."); return
        _,_,_,impact=self.command.currentData()
        line = raw
        if self.nick and not self.session.oper:
            QMessageBox.warning(self, "IRCop", "A sessão perdeu o status de IRCop.")
            return
        _,detected=classify(line,self.session.profile.services.values())
        if (impact or detected) and not self.confirm.isChecked():
            QMessageBox.warning(self,"Confirmação","Revise e confirme a ação antes de enviar."); return
        if self.parent().send(self.session,line,confirm=False):
            self.accept()

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"NexusIRC · {__version__}")
        self.setWindowIcon(QIcon(ICON))
        self.resize(1280,780)
        self.setMinimumSize(1000,540)
        self.profiles=load_profiles()
        self.sessions={}
        self.history=History()
        self.mentions = deque(maxlen=300)
        self.bans = None
        self.directories = {}
        self.bridge=Bridge()
        self.bridge.message.connect(self.on_message)
        self.bridge.status.connect(self.on_status)
        self.bridge.certificate.connect(self.confirm_certificate)
        self.current=(None,None)
        self.dark=True
        self.badge_count = 0
        self.completion=QCompleter(self); self.completion.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.nick_model=QStringListModel(self); self.completion.setModel(self.nick_model)
        outer=QWidget(); self.setCentralWidget(outer); main=QVBoxLayout(outer); main.setContentsMargins(14,14,14,8); main.setSpacing(12)
        top=QHBoxLayout()
        top.setSpacing(4)
        logo = QLabel()
        logo.setObjectName("brandLogo")
        logo.setPixmap(QIcon(ICON).pixmap(28, 28))
        logo.setAccessibleName("Logo NexusIRC")
        top.addWidget(logo)
        brand=QLabel("NexusIRC"); brand.setObjectName("brand"); top.addWidget(brand)
        top.addSpacing(12)
        self.new_btn=button("Nova rede",self.new_network,True); top.addWidget(self.new_btn)
        self.connect_btn=button("Conectar",self.connect_current); top.addWidget(self.connect_btn)
        self.disconnect_btn=button("Desconectar",self.disconnect_current); top.addWidget(self.disconnect_btn)
        top.addSpacing(9)
        self.join_btn=button("Entrar em canal",self.join_channel); top.addWidget(self.join_btn)
        self.query_btn=button("Abrir PVT",self.open_private); top.addWidget(self.query_btn)
        self.away_btn=button("Away",self.toggle_away)
        top.addStretch()
        self.logs_btn = button("Logs", self.show_logs)
        top.addWidget(self.logs_btn)
        settings = QPushButton("Configurações")
        self.settings = QMenu(settings)
        self.edit_action = self.settings.addAction("Editar perfil…", self.edit_profile)
        self.favorites_action = self.settings.addAction("Favoritos…", lambda: self.manage_list(True))
        self.ignored_action = self.settings.addAction("Ignorados…", lambda: self.manage_list(False))
        self.alias_action = self.settings.addAction("Aliases…", self.edit_aliases)
        self.services_action = self.settings.addAction("Nomes dos serviços…", self.edit_services)
        self.oper_action = self.settings.addAction("IRCop…", self.show_oper)
        self.settings.addSeparator()
        self.settings.addAction("Menções…", self.show_mentions)
        self.alerts = alerts_menu(self)
        self.export_action = self.settings.addAction("Exportar perfis…", self.export_settings)
        self.settings.addSeparator()
        self.updates = UpdatesDialog(self)
        self.settings.addAction("Atualizações…", self.updates.check)
        self.theme_action = self.settings.addAction("Tema claro", self.toggle_theme)
        settings.setMenu(self.settings)
        self.settings.aboutToShow.connect(lambda: menu_icons(self.settings, self.dark))
        top.addWidget(settings)
        self.toolbar_icons = (
            (self.new_btn, "new"), (self.connect_btn, "power"), (self.disconnect_btn, "exit"),
            (self.join_btn, "join"), (self.query_btn, "chat"), (self.away_btn, "away"),
            (self.logs_btn, "logs"), (settings, "settings"),
        )
        for widget, _ in self.toolbar_icons:
            widget.setProperty("toolbar", True)
            widget.setIconSize(TOOLBAR_ICON_SIZE)
        self.update_toolbar_icons()
        main.addLayout(top)
        split=QSplitter(); split.setChildrenCollapsible(False); main.addWidget(split,1)
        left=QFrame(); left.setObjectName("rail"); l=QVBoxLayout(left); l.setContentsMargins(10,12,10,10)
        l.addWidget(muted("REDES E CONVERSAS"))
        self.tree=ConversationTree()
        self.tree.currentItemChanged.connect(self.selection)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.tree_menu)
        l.addWidget(self.tree,1)
        split.addWidget(left)
        center=QWidget(); c=QVBoxLayout(center); c.setContentsMargins(8,0,8,0); c.setSpacing(9)
        header=QFrame(); header.setObjectName("header"); h=QVBoxLayout(header); h.setContentsMargins(12,10,12,10)
        titles = QHBoxLayout()
        self.heading = QLabel("Bem-vindo ao NexusIRC")
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.heading.setObjectName("heading")
        titles.addWidget(self.heading, 1)
        self.topic_btn = button("Alterar tópico", self.edit_topic)
        titles.addWidget(self.topic_btn)
        self.private_btn = button("Abrir PVT", self.whois_private)
        titles.addWidget(self.private_btn)
        h.addLayout(titles)
        self.subtitle=muted("Adicione uma rede IRC ou sua ZNC para começar.")
        self.subtitle.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                              Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                              Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.subtitle.setOpenExternalLinks(False)
        self.subtitle.linkActivated.connect(self.open_external_link)
        h.addWidget(self.subtitle)
        self.topic_details = muted("")
        self.topic_details.setOpenExternalLinks(False)
        self.topic_details.linkActivated.connect(lambda value: self.chat_link_clicked(QUrl(value)))
        self.topic_details.hide()
        h.addWidget(self.topic_details)
        c.addWidget(header)
        self.chat=QTextBrowser(); self.chat.setOpenExternalLinks(False); self.chat.setOpenLinks(False); c.addWidget(self.chat,1)
        self.chat.anchorClicked.connect(self.chat_link_clicked)
        self.chat.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.chat.customContextMenuRequested.connect(self.chat_menu)
        self.preview = QLabel()
        self.preview.setTextFormat(Qt.TextFormat.RichText)
        self.preview.setWordWrap(True)
        self.preview.setMaximumHeight(72)
        self.preview.hide()
        c.addWidget(self.preview)
        footer=QHBoxLayout(); self.entry=IrcLineEdit(); self.entry.setPlaceholderText("Mensagem ou /comando"); self.entry.returnPressed.connect(self.submit)
        self.tab_cycle = None
        self.entry.installEventFilter(self)
        self.private_copy = None
        QApplication.clipboard().dataChanged.connect(self.track_copy)
        self.entry.textEdited.connect(self.track_private_draft)
        self.reply_box = QFrame()
        self.reply_box.setObjectName("replyBox")
        reply_layout = QHBoxLayout(self.reply_box)
        reply_layout.setContentsMargins(10, 4, 5, 4)
        self.reply_label = QLabel()
        self.reply_label.setWordWrap(True)
        self.reply_label.setTextFormat(Qt.TextFormat.RichText)
        reply_layout.addWidget(self.reply_label, 1)
        cancel = button("×", self.cancel_reply)
        cancel.setAccessibleName("Cancelar resposta")
        cancel.setToolTip("Cancelar resposta (Esc)")
        reply_layout.addWidget(cancel)
        self.reply_box.hide()
        c.addWidget(self.reply_box)
        self.entry.setToolTip("Ctrl+K para cores IRC · Ctrl+B para negrito · Ctrl+O para restaurar")
        self.entry.textChanged.connect(self.preview_message)
        self.entry.setCompleter(self.completion); footer.addWidget(self.entry,1)
        self.format_btn = QPushButton("Formatar")
        self.format_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.format_btn.setToolTip("Selecione um trecho ou escolha um estilo antes de digitar")
        self.format_btn.setMenu(self.entry.format_menu(self.format_btn))
        self.format_btn.setIconSize(TOOLBAR_ICON_SIZE)
        self.format_btn.setIcon(symbol("format", self.dark, toolbar=True))
        footer.addWidget(self.format_btn)
        self.color_btn = QPushButton()
        self.color_btn.setAccessibleName("Cor padrão das mensagens")
        self.color_btn.setMenu(color_menu(self.color_btn, self.set_message_color))
        self.preferences = QSettings(str(config.ROOT / "appearance.ini"), QSettings.Format.IniFormat, self)
        color = str(self.preferences.value("messageColor", 99))
        self.show_message_color(int(color) if color.isascii() and color.isdigit() and len(color) <= 2 else 99)
        footer.addWidget(self.color_btn)
        footer.addWidget(self.away_btn)
        self.send_btn=button("Enviar",self.submit,True); footer.addWidget(self.send_btn); c.addLayout(footer)
        split.addWidget(center)
        self.sidebar = right = QFrame(); right.setObjectName("right"); r=QVBoxLayout(right); r.setContentsMargins(12,12,12,12)
        self.nick_label=muted("USUÁRIOS"); r.addWidget(self.nick_label)
        self.nick_filter=QLineEdit(); self.nick_filter.setPlaceholderText("Filtrar nicks"); self.nick_filter.textChanged.connect(self.update_nicks); r.addWidget(self.nick_filter)
        self.nicks=QListWidget(); self.nicks.itemDoubleClicked.connect(lambda item:self.query(item.data(ROLE)))
        self.nicks.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu); self.nicks.customContextMenuRequested.connect(self.nick_menu)
        r.addWidget(self.nicks,1)
        split.addWidget(right); split.setSizes([272,778,230]); split.setStretchFactor(1,1)
        self.statusBar().showMessage("Offline · Nenhuma rede selecionada")
        self.tray=None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray=QSystemTrayIcon(self.windowIcon(),self); self.tray.show()
        quick_action = self.settings.addAction("Buscar conversa…", self.quick_search)
        quick_action.setShortcut(QKeySequence("Ctrl+P"))
        self.addAction(quick_action)
        QShortcut(QKeySequence("Ctrl+F"),self).activated.connect(self.find_message)
        QShortcut(QKeySequence("Ctrl+Return"),self).activated.connect(self.submit)
        for p in self.profiles: self.add_profile(p)
        if self.profiles:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self.refresh_controls()
        if not self.profiles:
            self.welcome()

    def setup_first_run(self):
        if self.profiles:
            for p in list(self.profiles):
                if p.auto_connect and p.id in self.sessions:
                    self.connect_session(self.sessions[p.id])
            return
        try:
            profile = first_profile()
        except OSError as exc:
            QMessageBox.warning(self, "Configuração inicial", f"Não foi possível criar a rede. {exc}")
            return
        if profile:
            self.profiles.append(profile)
            s = self.add_profile(profile)
            self.tree.setCurrentItem(s.item)
            self.start(s, "", "")

    def welcome(self):
        self.heading.setText("Bem-vindo ao NexusIRC")
        self.topic_details.hide()
        self.subtitle.setTextFormat(Qt.TextFormat.PlainText)
        self.subtitle.setText("Adicione uma rede IRC ou sua ZNC para começar.")
        self.chat.setHtml("<h2 style='color:#b3baff'>Seu IRC, do seu jeito.</h2><p>Crie um perfil para entrar em uma rede ou conectar sua ZNC.</p><p>Abra Configurações para personalizar seus aliases e acessar as ferramentas de IRCop.</p>")

    def add_profile(self,p):
        item=QTreeWidgetItem([p.name+"  · offline"]); item.setData(0,ROLE,(p.id,STATUS)); self.tree.addTopLevelItem(item)
        item.setIcon(0, symbol("network", self.dark))
        s=Session(p,item,nick=p.nick); self.sessions[p.id]=s
        item.setExpanded(True); return s

    def active(self):
        return self.sessions.get(self.current[0]), self.current[1]

    def new_network(self):
        d=ProfileDialog(self)
        if d.exec()!=QDialog.DialogCode.Accepted:return
        p=d.result_profile; self.profiles.append(p); s=self.add_profile(p); self.persist()
        self.tree.setCurrentItem(s.item)

    def saved_profile(self, s):
        return next((p for p in self.profiles if p.id == s.profile.id), s.profile)

    def edit_profile(self):
        s, _ = self.active()
        if not s:
            return
        dialog = ProfileDialog(self, self.saved_profile(s))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        profile = dialog.result_profile
        self.profiles = [profile if p.id == profile.id else p for p in self.profiles]
        if not s.running():
            s.profile, s.nick = profile, profile.nick
            s.item.setText(0, profile.name + "  · offline")
        else:
            # Never change the transport or TLS flag underneath a live connection.
            s.profile.history = profile.history
            s.profile.quit_message = profile.quit_message
        self.persist()
        self.render()
        self.refresh_controls()

    def connect_current(self, checked=False):
        s, _ = self.active()
        if not s:
            self.new_network()
            return
        self.connect_session(s)

    def connect_session(self, s):
        if s.running():
            return
        profile = self.saved_profile(s)
        password = sasl = ""
        if not profile.tls and (profile.saved_pass or profile.ask_pass or profile.sasl_user):
            QMessageBox.warning(self, "Configuração", "Ative TLS no perfil para conectar com senha.")
            return
        if not profile.tls and QMessageBox.question(
                self, "Conexão sem TLS", "O tráfego ficará em texto aberto. Continuar?"
        ) != QMessageBox.StandardButton.Yes:
            return
        ask_pass = profile.ask_pass and not profile.saved_pass
        if ask_pass or profile.sasl_user:
            dialog = CredentialsDialog(self, profile, ask_pass)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            sasl = dialog.sasl.text()
            if profile.sasl_user and not sasl:
                QMessageBox.warning(self, "SASL", "Informe a senha SASL.")
                return
            if ask_pass:
                password = dialog.password.text()
                if not password:
                    QMessageBox.warning(self, "PASS / ZNC", "Informe a senha PASS / ZNC.")
                    return
                if dialog.remember_pass.isChecked():
                    try:
                        store_server_password(profile, password)
                    except (ValueError, KeyringError) as exc:
                        QMessageBox.warning(self, "PASS / ZNC", str(exc))
                        return
                    self.persist()
        s.profile, s.nick = profile, profile.nick
        self.start(s, password, sasl)

    def start(self,s,password,sasl):
        profile = replace(s.profile, services=dict(s.profile.services))
        try:
            if profile.saved_pass and not password:
                password = secret(profile, "pass") if profile.tls else ""
                if not password:
                    raise KeyringError("Senha PASS / ZNC não encontrada. Atualize a senha em Editar perfil.")
            nick_password = secret(profile, "nick") if profile.tls and profile.identify_nick else ""
            oper_password = secret(profile, "oper") if profile.tls and profile.auto_oper else ""
        except KeyringError as exc:
            QMessageBox.warning(self, "Chaveiro", str(exc))
            return
        if (profile.identify_nick and not nick_password) or (profile.auto_oper and not oper_password):
            QMessageBox.warning(self, "Chaveiro", "Senha não encontrada. Atualize o NickServ no perfil ou a senha em Configurações → IRCop.")
            return
        pid=s.profile.id; token=object(); s.token=token
        s.client=IRCConnection(profile,password,sasl,lambda m:self.bridge.message.emit(pid,token,m),
                               lambda t,r:self.bridge.status.emit(pid,token,t,r),
                               nick_password=nick_password, oper_password=oper_password,
                               on_certificate=lambda pem, result: self.bridge.certificate.emit(pid, token, pem, result))
        s.client.start(); self.refresh_controls()

    def confirm_certificate(self, pid, token, pem, result):
        approved = False
        try:
            s = self.sessions.get(pid)
            if not s or s.token is not token or s.client.stop_event.is_set():
                return
            p = s.profile
            pin = certificate_for(p, pem)
            digest = fingerprint(pem)
            text = (f"O servidor {escape(p.host)}:{p.port} apresentou um certificado autoassinado.\n\n"
                    f"Impressão digital SHA-256\n{digest[:47]}\n{digest[48:]}\n\n"
                    "Confirme os números com o administrador por outro meio. Se forem diferentes ou "
                    "você não puder conferir, escolha Não. Aceitar um certificado falso pode expor suas senhas.\n\n"
                    "Confiar somente neste certificado para este servidor e porta?")
            if QMessageBox.question(self, "Verificar certificado TLS", text,
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            saved = self.saved_profile(s)
            if (self.sessions.get(pid) is not s or s.token is not token or s.client.stop_event.is_set()
                    or not saved.tls or certificate_for(saved, pem) != pin):
                return
            save_profiles([replace(row, trusted_certificate=pin) if row.id == pid else row
                           for row in self.profiles])
            saved.trusted_certificate = p.trusted_certificate = pin
            approved = True
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Certificado TLS", f"Não foi possível confirmar o certificado. {exc}")
        finally:
            result.put(approved)

    def persist(self):
        try: save_profiles(self.profiles)
        except OSError as exc: QMessageBox.warning(self,"Configuração",f"Não foi possível salvar: {exc}")

    def disconnect_current(self):
        s,_=self.active()
        if s and s.client:
            s.client.stop(s.profile.quit_message)
            self.disconnected(s)

    def disconnected(self, s):
        # Ignore callbacks already queued for the connection being closed.
        s.token = object()
        self.on_status(s.profile.id, s.token, "Desconectado", False)

    def remove_network(self, s):
        profile = self.saved_profile(s)
        pid = profile.id
        if self.sessions.get(pid) is not s:
            return
        prompt = (f"Remover <b>{escape(profile.name)}</b> ({escape(profile.host)}:{profile.port})?<br><br>"
                  "A conexão será encerrada e o perfil, os aliases e as senhas desta rede serão removidos. "
                  "Os logs gravados continuam disponíveis em <b>Logs</b>. Os temporários serão descartados.")
        if QMessageBox.question(self, "Remover rede", prompt, QMessageBox.StandardButton.Yes |
                                QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        remaining = [p for p in self.profiles if p.id != pid]
        try:
            self.history.archive(profile)
            save_profiles(remaining)
        except (OSError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Remover rede", f"Não foi possível remover a rede. {exc}")
            return
        self.profiles = remaining
        self.mentions = deque((row for row in self.mentions if row[0] != pid), maxlen=300)
        directory = self.directories.pop(pid, None)
        if directory:
            directory.close()
            directory.deleteLater()
        del self.sessions[pid]
        s.ready = s.oper = False
        s.away_pending = s.announcement = None
        s.whois.clear()
        if s.client:
            s.client.stop(s.profile.quit_message)
            if s.client.thread:
                s.client.thread.join(0.6)
        index = self.tree.indexOfTopLevelItem(s.item)
        selected = self.current[0] == pid
        if selected:
            self.current = (None, None)
            self.entry.clear()
            self.nick_filter.clear()
            self.tree.setCurrentItem(None)
        self.tree.takeTopLevelItem(index)
        if selected and self.sessions:
            self.tree.setCurrentItem(self.tree.topLevelItem(min(index, self.tree.topLevelItemCount() - 1)))
        if not self.sessions:
            self.welcome()
            self.update_nicks()
        self.update_badge()
        self.refresh_controls()
        try:
            forget_profile(pid)
        except KeyringError as exc:
            QMessageBox.warning(self, "Rede removida", str(exc))

    def get_conv(self,s,name):
        if name == OPER_STATUS and not s.oper:
            name = ALERTS
        key=s.key(name)
        if key not in s.convs:
            item = s.item
            if name != STATUS:
                if not s.groups:
                    s.groups = {title: ConversationGroup(s.item, title, self.dark) for title in GROUPS}
                item = QTreeWidgetItem(s.groups[s.group_for(name)], [name.removeprefix("• ")])
                item.setData(0, ROLE, (s.profile.id, name))
                self.decorate_conversation(item, name)
            conv=Conversation(name,item); s.convs[key]=conv
            if s.profile.history and self.history_allowed(s,name):
                try:
                    for stamp, sender, body in self.history.last(s.profile.id,key):
                        self.add_day(conv, stamp)
                        conv.rows.append((stamp[-5:], sender, body, False))
                except Exception: self.statusBar().showMessage("Não foi possível carregar o histórico.")
        return s.convs[key]

    def history_allowed(self,s,name):
        return not informational(name) and not s.is_service(name)

    def decorate_conversation(self, item, name):
        icon = {ALERTS: "logs", OPER_STATUS: "shield"}.get(name)
        if name.startswith(WHOIS):
            icon = "search"
        if icon:
            item.setIcon(0, symbol(icon, self.dark))

    def regroup(self, s):
        for conv in s.convs.values():
            if conv.name == STATUS:
                continue
            old = conv.item.parent()
            new = s.groups[s.group_for(conv.name)]
            if old is new:
                continue
            selected = self.tree.currentItem() is conv.item
            blocked = self.tree.blockSignals(True)
            try:
                old.removeChild(conv.item)
                new.addChild(conv.item)
                if selected:
                    self.tree.setCurrentItem(conv.item)
            finally:
                self.tree.blockSignals(blocked)
            old.refresh()
            new.refresh()

    def open_conv(self,s,name):
        conv=self.get_conv(s,name)
        s.item.setExpanded(True)
        if conv.item.parent():
            conv.item.parent().setExpanded(True)
        self.tree.setCurrentItem(conv.item); return conv

    def remove_conversation(self, s, name):
        key = s.key(name)
        if s.is_channel(name):
            s.departed.add(key)
        conv = s.convs.get(key)
        if not conv or conv.name == STATUS:
            return
        if self.bans and self.bans.conv is conv:
            self.bans.reject()
        conv.leave()
        group = conv.item.parent()
        if self.current == (s.profile.id, conv.name):
            index = group.indexOfChild(conv.item)
            sibling = group.child(index - 1) if index > 0 else group.child(index + 1)
            if sibling and informational(sibling.data(0, ROLE)[1]):
                sibling = None
            self.tree.setCurrentItem(sibling or s.item)
        s.whois[:] = [lookup for lookup in s.whois if lookup.view != conv.name]
        group.removeChild(conv.item)
        group.refresh()
        del s.convs[key]
        self.update_badge()

    def display_reply(self, conv):
        if conv.reply:
            nick, excerpt = conv.reply[:2]
            self.reply_label.setText(f"<b>Respondendo a {escape(nick)}</b><br>{escape(excerpt)}")
        self.reply_box.setVisible(bool(conv.reply))

    def cancel_reply(self):
        s, name = self.active()
        if s:
            conv = self.get_conv(s, name)
            conv.reply = ()
            self.display_reply(conv)
            self.entry.setFocus()

    def reply_target(self, url):
        s, name = self.active()
        if not s or informational(name):
            return None
        for kind, raw, source in self.get_conv(s, name).sources.values():
            if kind == "PRIVMSG" and str(source) == url.path():
                msg = parse(raw)
                if len(msg.params) >= 2:
                    msgid = msg.tags.get("msgid", "")
                    if not re.fullmatch(r"[a-zA-Z0-9._/+:-]{1,256}", msgid):
                        msgid = ""
                    return msg.nick, clean_text(msg.params[-1])[:180], msgid, source
        return None

    def start_reply(self, url):
        target = self.reply_target(url)
        if target:
            s, name = self.active()
            conv = self.get_conv(s, name)
            conv.reply = target
            self.display_reply(conv)
            self.entry.setFocus()

    def jump_to_source(self, number):
        block = self.chat.document().begin()
        while block.isValid():
            part = block.begin()
            while not part.atEnd():
                if part.fragment().charFormat().anchorHref() == f"raw:{number}":
                    cursor = QTextCursor(block)
                    cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
                    self.chat.setTextCursor(cursor)
                    self.chat.ensureCursorVisible()
                    return
                part += 1
            block = block.next()
        self.statusBar().showMessage("A mensagem original já saiu da conversa carregada.", 4000)

    def track_copy(self):
        s, name = self.active()
        selected = self.chat.textCursor().selectedText().replace("\u2029", "\n")
        copied = QApplication.clipboard().text()
        if selected and copied == selected and s and not (s.is_channel(name) or informational(name)):
            self.private_copy = (name, copied)
        else:
            self.private_copy = None

    def track_private_draft(self, text):
        s, name = self.active()
        if s:
            conv = self.get_conv(s, name)
            if not text:
                conv.private_origin = ""
            elif self.private_copy and self.private_copy[1] in text:
                conv.private_origin = self.private_copy[0]

    def eventFilter(self, obj, event):
        if obj is self.entry and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                s, name = self.active()
                if s and self.get_conv(s, name).reply:
                    self.cancel_reply()
                    return True
            if event.key() == Qt.Key.Key_Tab and event.modifiers() == Qt.KeyboardModifier.NoModifier:
                s, name = self.active()
                if s and s.is_channel(name):
                    text = self.entry.text()
                    pos = self.entry.cursorPosition()
                    if self.tab_cycle and self.tab_cycle[:2] == (text, pos):
                        _, _, left, right, names, index = self.tab_cycle
                        index = (index + 1) % len(names)
                    else:
                        match = re.search(r"\S+$", text[:pos])
                        if not match:
                            return False
                        left, right = text[:match.start()], text[pos:]
                        names = sorted(s.ranks.split(n)[1] for k, n in self.get_conv(s, name).nicks.items()
                                       if k.startswith(s.key(match.group())))
                        index = 0
                    if names:
                        before = left + names[index] + (" " if left else ": ")
                        self.entry.setText(before + right)
                        self.entry.setCursorPosition(len(before))
                        self.tab_cycle = (self.entry.text(), len(before), left, right, names, index)
                        return True
            self.tab_cycle = None
        return super().eventFilter(obj, event)

    @staticmethod
    def forget_row(conv, row):
        source = conv.sources.pop(id(row), None)
        conv.links.pop(id(row), None)
        if source:
            for msgid in [key for key, value in conv.ids.items() if value == source[2]]:
                del conv.ids[msgid]

    def add_day(self, conv, stamp):
        day = stamp.split(" ")[0]
        if not re.fullmatch(r"\d{2}/\d{2}/\d{4}", day) or conv.last_day == day:
            return None
        previous, conv.last_day = conv.last_day, day
        if previous:
            if len(conv.rows) == conv.rows.maxlen:
                self.forget_row(conv, conv.rows[0])
            row = ("", "•", calendar_label(day), False)
            conv.rows.append(row)
            return row
        return None

    def inspect_modes(self, s, name):
        conv = self.get_conv(s, name)
        lines = [f"+{mode} · {MODE_LABELS.get(mode, 'Modo específico desta rede')}" for mode in sorted(conv.modes)]
        QMessageBox.information(self, f"Modos de {name}", "\n".join(lines) or "Nenhum modo conhecido.")

    def user_card(self, s, nick):
        if self.send(s, "WHOIS " + atom(nick)) and s.whois:
            lookup = s.whois[-1]
            for conv in s.convs.values():
                if conv.joined and s.key(nick) in conv.nicks:
                    lookup.add("Em comum", conv.name + " · " + conv.nicks[s.key(nick)])

    def selection(self,current,previous):
        if not current: return
        value=current.data(0,ROLE)
        if not value: return
        prior, target = self.active()
        if prior and prior.key(target) in prior.convs:
            prior.convs[prior.key(target)].draft = self.entry.text()
        self.tab_cycle = None
        self.current=tuple(value); s,name=self.active(); conv=self.get_conv(s,name)
        self.entry.setText(conv.draft)
        self.display_reply(conv)
        self.mark_read()
        self.render()
        self.refresh_controls()

    def mark_read(self):
        s, name = self.active()
        if not s or not name:
            return
        conv = self.get_conv(s, name)
        conv.unread = conv.attention = 0
        conv.mentioned = False
        self.set_item_label(s, conv)
        self.update_badge()

    def changeEvent(self, event):
        super().changeEvent(event)
        if (event.type() in (QEvent.Type.ActivationChange, QEvent.Type.WindowStateChange)
                and hasattr(self, "current") and self.isActiveWindow() and not self.isMinimized()):
            self.mark_read()

    def update_badge(self):
        count = sum(c.attention for s in self.sessions.values() for c in s.convs.values())
        if count == self.badge_count:
            return
        self.badge_count = count
        icon = app_icon(count)
        self.setWindowIcon(icon)
        QApplication.setWindowIcon(icon)
        if self.tray:
            self.tray.setIcon(icon)
            self.tray.setToolTip(f"NexusIRC · {count} pendente(s)" if count else "NexusIRC")
        update_dock(count)

    def set_item_label(self,s,conv):
        if conv.name != STATUS:
            conv.item.setText(0, conv.name.removeprefix("• ") + (f"  ({conv.unread})" if conv.unread else ""))
            conv.item.setData(0, UNREAD_ROLE, conv.unread)
            conv.item.parent().refresh()
            font = conv.item.font(0)
            font.setBold(conv.mentioned)
            conv.item.setFont(0, font)

    def finish_playback(self, s, name):
        if s.key(name) not in s.convs:
            return
        previous, s.incoming = s.incoming, None
        try:
            conv = s.convs[s.key(name)]
            messages, mentions_count, topics, first = conv.playback_counts
            self.add_row(s, name, "•", PLAYBACK_END, outgoing=True)
            row = conv.rows[-1]
            summary = " · ".join((f"{messages} " + ("mensagem" if messages == 1 else "mensagens"),
                                  f"{mentions_count} " + ("menção" if mentions_count == 1 else "menções"),
                                  f"{topics} " + ("mudança" if topics == 1 else "mudanças") + " de tópico"))
            conv.links[id(row)] = (summary, first)
            conv.playback_counts = [0, 0, 0, None]
            if self.active() == (s, conv.name):
                self.render()
        finally:
            s.incoming = previous

    def finish_timed_playback(self, s, name, token):
        key = s.key(name)
        if s.timed_playback.get(key) is token:
            del s.timed_playback[key]
            self.finish_playback(s, name)

    def add_row(self, s, name, sender, body, stamp=None, save=False, highlight=False, private=False, outgoing=False):
        conv = self.get_conv(s, name)
        stamp = stamp or datetime.now().strftime("%d/%m/%Y %H:%M")
        sender = clean_text(sender)
        if s.is_channel(name) and sender != "•":
            prefix, _ = s.ranks.split(conv.nicks.get(s.key(sender), sender))
            sender = prefix + sender
        incoming = s.incoming
        batch = incoming.tags.get("batch") if incoming else None
        key = s.key(name)
        replay = batch in s.playback or key in s.legacy_playback
        if batch in s.playback:
            s.playback[batch].add(conv.name)
        elif incoming and save and incoming.command in ("PRIVMSG", "NOTICE") and not replay:
            # Some bouncers send server-time on buffered lines without BATCH.
            when = incoming.tags.get("time", "")
            try:
                event_time = datetime.fromisoformat(when.replace("Z", "+00:00")).timestamp()
            except (ValueError, OverflowError, OSError):
                event_time = None
            if event_time is not None and event_time < s.registered_at - 2:
                replay = True
                if key not in s.timed_playback:
                    timer = QTimer(self)
                    timer.setSingleShot(True)
                    timer.timeout.connect(lambda: self.finish_timed_playback(s, name, timer))
                    timer.timeout.connect(timer.deleteLater)
                    s.timed_playback[key] = timer
                s.timed_playback[key].start(1200)
            elif key in s.timed_playback:
                timer = s.timed_playback[key]
                timer.stop()
                self.finish_timed_playback(s, name, timer)
                timer.deleteLater()
        day_row = self.add_day(conv, stamp)
        row = (stamp[-5:], sender, body, highlight)
        if len(conv.rows) == conv.rows.maxlen:
            self.forget_row(conv, conv.rows[0])
        conv.rows.append(row)
        source = None
        if incoming and incoming.raw and not isinstance(body, Whois):
            source = next(SOURCE_IDS)
            # Only received lines, kept in memory for the lifetime of the visible row.
            conv.sources[id(row)] = (incoming.command, incoming.raw, source)
        if incoming and source and incoming.command == "PRIVMSG":
            msgid = incoming.tags.get("msgid")
            if msgid:
                conv.ids[msgid] = source
            original = incoming.tags.get("+draft/reply")
            if original:
                jump = conv.ids.get(original)
                target = next((parse(raw) for _, raw, ref in conv.sources.values() if ref == jump), None)
                label = f"{target.nick} · {clean_text(target.params[-1])[:180]}" if target else "Mensagem original fora da conversa carregada"
                conv.links[id(row)] = (label, jump)
        if replay and incoming:
            counts = conv.playback_counts
            counts[0] += incoming.command in ("PRIVMSG", "NOTICE")
            counts[1] += bool(highlight)
            counts[2] += incoming.command == "TOPIC"
            if highlight and counts[3] is None:
                counts[3] = source
        record_kind = ""
        if incoming and s.is_channel(name):
            kind = incoming.command
            if kind in ("JOIN", "PART", "QUIT", "PRIVMSG") and not s.ignores(incoming.nick):
                s.seen[s.key(incoming.nick)] = f"{stamp} · {name} · {body}"
                if kind != "PRIVMSG" and s.profile.history:
                    save = True
            if kind == "KICK" or (kind == "MODE" and len(incoming.params) > 1 and
                    any(mode in s.ranks.modes + "b" for mode, _, _ in s.ranks.operations(incoming.params[1], incoming.params[2:]))):
                record_kind = "moderation"
                if s.profile.history:
                    save = True
                else:
                    s.moderation.setdefault(key, deque(maxlen=1000)).append(f"{stamp} · {body}")
        if day_row and self.current == (s.profile.id, conv.name):
            self.append_html(*day_row)
        if highlight and not outgoing and self.history_allowed(s, name):
            self.mentions.append((s.profile.id, conv.name, stamp, sender, body))
        if save and self.history_allowed(s, name):
            key = s.key(name)
            saved = False
            if s.profile.history:
                try:
                    self.history.add(s.profile.id, key, stamp, sender, body, record_kind)
                    saved = True
                except Exception:
                    self.statusBar().showMessage("Falha ao gravar histórico.")
            if not saved:
                s.logs.append((stamp, key, sender, body))
        selected = self.current == (s.profile.id, conv.name)
        if self.hidden_event(s, conv, row):
            return
        if selected:
            self.append_html(*row, source=source, link=conv.links.get(id(row)))
        if outgoing or replay:
            return
        if not selected or self.isMinimized() or not self.isActiveWindow():
            conv.unread += 1
            until, allow_mentions = s.muted.get(key, (0, False))
            if (highlight or private) and (until <= time.time() or (highlight and allow_mentions)):
                conv.mentioned = True
                conv.attention += 1
                self.update_badge()
                if alert_allowed(self.alerts, highlight, private):
                    QApplication.alert(self, 3000)
                    if self.tray:
                        self.tray.showMessage(f"{s.profile.name} · {name}", f"Nova mensagem de {sender}")
            self.set_item_label(s, conv)

    def update_toolbar_icons(self):
        for widget, name in self.toolbar_icons:
            widget.setIcon(symbol(name, self.dark, toolbar=True))

    def toggle_theme(self):
        self.dark=not self.dark
        QApplication.instance().setStyleSheet(DARK if self.dark else LIGHT)
        self.theme_action.setText("Tema claro" if self.dark else "Tema escuro")
        self.update_toolbar_icons()
        self.format_btn.setIcon(symbol("format", self.dark, toolbar=True))
        for session in self.sessions.values():
            session.item.setIcon(0, symbol("network", self.dark))
            for group in session.groups.values():
                group.apply_theme(self.dark)
            for conv in session.convs.values():
                self.decorate_conversation(conv.item, conv.name)
        self.refresh_controls()
        self.preview_message(self.entry.text())
        self.render()

    def show_message_color(self, color):
        self.message_color = color
        icon = QIcon()
        if color < len(PALETTE):
            swatch = QPixmap(14, 14)
            swatch.fill(QColor(PALETTE[color]))
            icon = QIcon(swatch)
        self.color_btn.setIcon(icon)
        choice = "da rede" if color == 99 else f"{color:02d}"
        self.color_btn.setText("Cor padrão · " + choice)
        self.color_btn.setToolTip("Aplica esta cor às próximas mensagens e guarda a escolha ao fechar o NexusIRC.")
        self.color_btn.setAccessibleName("Cor padrão das mensagens: " + choice)

    def set_message_color(self, color):
        self.preferences.setValue("messageColor", color)
        self.show_message_color(color)
        self.statusBar().showMessage("Cor padrão salva para as próximas mensagens.", 4000)

    def preview_message(self, text):
        # Don't echo passwords or arbitrary commands into a second widget.
        if TOKEN.search(text) and (not text.lstrip().startswith("/") or text.startswith(("/me ", "/topic "))):
            self.preview.setText("<b>Prévia</b> &nbsp; " + label_html(self.preview, text))
            self.preview.show()
        else:
            self.preview.clear()
            self.preview.hide()

    def row_html(self,stamp,sender,body,highlight=False,source=None,link=None):
        s, name = self.active()
        text_color="#dce4f0" if self.dark else "#233147"
        muted_color = "#94a3b8" if self.dark else "#59697e"
        accent = "#94d3ca" if self.dark else "#24665e"
        time = f'<span style="color:{muted_color};font-size:11px">{escape(stamp)}</span>'
        if source is not None:
            time = f'<a href="raw:{source}" style="color:{muted_color};text-decoration:none">{time}</a>'
        if link:
            label, jump = link
            extra = escape(label)
            if jump:
                extra = f'<a href="jump:{jump}" style="color:{accent};text-decoration:none">{extra}</a>'
            time = f'<span style="color:{accent}">▏ {extra}</span><br>' + time
        if sender == "•" and not stamp:
            return f'<p align="center"><b>{escape(body)}</b></p>'
        if sender == "•" and body == PLAYBACK_END:
            return f'<p align="center" style="color:{accent};margin:8px"><b>{PLAYBACK_END}</b>{("<br>" + extra) if link else ""}</p>'
        if isinstance(body, Whois):
            fields = "".join(
                f'<br><span style="color:{muted_color}">{escape(label)}</span>&nbsp;&nbsp;{self.format_text(value)}'
                for label, value in body.details
            )
            if body.error:
                fields += "<br>" + escape(body.error)
            return (f'<p style="margin:10px 0;color:{text_color}">{time}&nbsp;&nbsp;'
                    f'<b style="color:{accent}">WHOIS · {escape(body.nick)}</b>{fields}</p>')
        if s and s.is_channel(name) and sender not in ("•", "Você"):
            prefix, nick = s.ranks.split(sender)
            label, color = nick_style(s.ranks.mode(prefix), self.dark)
            author = (f'<a href="nick:{quote(nick, safe="")}" '
                      f'title="{label} · Clique para WHOIS ou use o botão direito para mais opções" '
                      f'style="color:{color};text-decoration:none"><b>{escape(sender)}</b></a>')
        else:
            color = muted_color if sender == "•" else accent if sender == "Você" else nick_style("v", self.dark)[1]
            author = f'<b style="color:{color}">{escape(sender)}</b>'
        style = ""
        background = None
        if highlight:
            background, ink = ("#453822", "#ffda78") if self.dark else ("#fff0c2", "#734900")
            style = f"background-color:{background};"
            time += f'&nbsp;&nbsp;<b style="color:{ink}">@ menção</b>'
        links = conversation_links(body, s.chantypes) if s and (s.is_channel(name) or not informational(name)) else ()
        return (f'<p style="{style}margin:5px 0"><span style="{style}">{time}&nbsp;&nbsp;{author}&nbsp;&nbsp;'
                f'<span style="color:{text_color}">{self.format_text(body, background, links=links)}</span></span></p>')

    def append_html(self,*row,source=None,link=None):
        bar=self.chat.verticalScrollBar(); bottom=bar.maximum()-bar.value()<50
        self.chat.append(self.row_html(*row,source=source,link=link))
        if bottom: bar.setValue(bar.maximum())

    def format_text(self, text, background=None, *, links=()):
        return render_formatting(text, foreground="#dce4f0" if self.dark else "#233147",
                                 background=background or ("#101520" if self.dark else "#ffffff"), links=links)

    def display_topic(self, conv):
        if conv.modes:
            info = escape(conv.topic_info) + " · " if conv.topic_info else ""
            modes = escape("+" + "".join(sorted(conv.modes)))
            self.topic_details.setTextFormat(Qt.TextFormat.RichText)
            self.topic_details.setText(info + f'<a href="modes:channel" style="color:{("#82bdb6" if self.dark else "#24665e")};text-decoration:none">{modes}</a>')
        else:
            self.topic_details.setTextFormat(Qt.TextFormat.PlainText)
            self.topic_details.setText(conv.topic_info)
        self.topic_details.setVisible(bool(conv.topic_info or conv.modes))
        links = list(web_links(conv.topic))
        if links or TOKEN.search(conv.topic):
            self.subtitle.setTextFormat(Qt.TextFormat.RichText)
            self.subtitle.setText(label_html(self.subtitle, conv.topic, links=links))
        else:
            self.subtitle.setTextFormat(Qt.TextFormat.PlainText)
            self.subtitle.setText(conv.topic or ("Canal sem tópico" if conv.topic_known else "Tópico indisponível"))

    def render(self):
        s,name=self.active()
        if not s:return
        conv=self.get_conv(s,name)
        self.heading.setText(s.profile.name if name==STATUS else name.removeprefix("• "))
        self.subtitle.setTextFormat(Qt.TextFormat.PlainText)
        self.topic_details.hide()
        if s.is_channel(name):
            self.display_topic(conv)
        elif name == STATUS:
            self.subtitle.setText(f"{s.profile.host}:{s.profile.port}")
        elif name == HELP:
            self.subtitle.setText("Respostas a HELP e HELPOP desta rede")
        elif name == ALERTS:
            self.subtitle.setText("Modos de usuário, avisos e respostas da rede")
        elif name == OPER_STATUS:
            self.subtitle.setText("SNOTICES e notices de IRCop")
        elif name.startswith(WHOIS):
            self.subtitle.setText("Informações da rede · visíveis apenas para você")
        elif s.is_service(name):
            self.subtitle.setText("Serviço da rede")
        else:
            self.subtitle.setText("Conversa privada")
        self.chat.setHtml("".join(self.row_html(*row, source=conv.sources[id(row)][2] if id(row) in conv.sources else None, link=conv.links.get(id(row))) for row in conv.rows if not self.hidden_event(s, conv, row)))
        self.chat.moveCursor(QTextCursor.MoveOperation.End); self.update_nicks()

    def refresh_controls(self):
        s,name=self.active(); ready=bool(s and s.ready)
        running = bool(s and s.running())
        self.connect_btn.setEnabled(not running)
        self.disconnect_btn.setVisible(bool(running and name == STATUS))
        self.connect_btn.setVisible(not running)
        self.away_btn.setEnabled(ready and s.away_pending is None)
        self.away_btn.setText("Voltar" if s and s.away else "Away")
        self.away_btn.setToolTip("Avisar em todos os canais desta rede")
        try:
            self.logs_btn.setEnabled(bool(self.sessions or self.history.archives()))
        except (OSError, sqlite3.Error):
            self.logs_btn.setEnabled(self.history.exists())
        for action in (self.edit_action, self.alias_action, self.services_action, self.favorites_action, self.ignored_action):
            action.setEnabled(bool(s))
        self.export_action.setEnabled(bool(self.profiles))
        self.oper_action.setEnabled(bool(s))
        for b in (self.join_btn, self.query_btn, self.send_btn, self.entry, self.format_btn):
            b.setEnabled(ready)
        self.entry.setPlaceholderText("/comando" if name and informational(name) else "Mensagem ou /comando")
        self.private_btn.setVisible(bool(name and name.startswith(WHOIS)))
        self.refresh_channel_controls()
        if s:
            self.statusBar().showMessage(f"{'Online' if ready else 'Offline'} · {s.profile.name} · {s.nick}" + (" · IRCop" if s.oper else "") + (f" · Ausente · {clean_text(s.away)}" if s.away else ""))
        else: self.statusBar().showMessage("Offline · Nenhuma rede selecionada")

    def refresh_channel_controls(self):
        s, name = self.active()
        channel = bool(s and s.is_channel(name))
        self.sidebar.setVisible(channel)
        self.topic_btn.setVisible(channel and can_edit_topic(s, self.get_conv(s, name)))

    def update_nicks(self,*_):
        self.refresh_channel_controls()
        s,name=self.active(); self.nicks.clear()
        values=list(self.get_conv(s,name).nicks.values()) if s else []
        search=self.nick_filter.text().casefold()
        members = [s.ranks.split(entry) for entry in values]
        def rank(member):
            prefix, nick = member
            return (s.ranks.prefixes.index(prefix) if prefix else len(s.ranks.prefixes), s.key(nick))
        for prefix, nick in sorted(members, key=rank):
            if search not in (prefix + nick).casefold():
                continue
            label, color = nick_style(s.ranks.mode(prefix), self.dark)
            item = QListWidgetItem(prefix + nick)
            item.setData(ROLE, nick)
            item.setForeground(QColor(color))
            item.setToolTip(f"{label} · Clique duas vezes para conversar ou use o botão direito para mais opções")
            self.nicks.addItem(item)
        self.nick_label.setText(f"USUÁRIOS · {len(values)}")
        self.nick_model.setStringList([nick for _, nick in members])

    def set_oper(self, s, enabled):
        s.oper = enabled and s.ready
        if s.oper:
            self.get_conv(s, OPER_STATUS)
        elif s.key(OPER_STATUS) in s.convs:
            if self.current == (s.profile.id, OPER_STATUS):
                self.open_conv(s, ALERTS)
            self.remove_conversation(s, OPER_STATUS)
        if self.active()[0] is s:
            self.refresh_controls()

    def on_status(self,pid,token,status,ready):
        s=self.sessions.get(pid)
        if not s or s.token is not token:return
        s.ready=ready
        if ready:
            self.get_conv(s, ALERTS)
        else:
            directory = self.directories.pop(pid, None)
            if directory:
                directory.close()
                directory.deleteLater()
            s.registered_at = 0
            s.legacy_playback.clear()
            for timer in s.timed_playback.values():
                timer.stop()
                timer.deleteLater()
            s.timed_playback.clear()
            s.playback.clear()
            s.away = ""
            if self.bans and self.bans.session is s:
                self.bans.reject()
            s.away_pending = s.announcement = None
            self.set_oper(s, False)
            s.whois.clear()
            for conv in s.convs.values():
                conv.leave()
        s.item.setText(0,s.profile.name+("  · online" if ready else "  · offline"))
        self.add_row(s,STATUS,"•",status)
        if self.current[0]==pid:
            self.refresh_controls(); self.update_nicks()
            if not ready and s.is_channel(self.current[1]):
                self.display_topic(s.convs[s.key(self.current[1])])
            if not ready: QTimer.singleShot(300,self.refresh_controls)

    def on_message(self,pid,token,m):
        s=self.sessions.get(pid)
        if not s or s.token is not token:return
        if m.command == "001":
            try:
                s.registered_at = datetime.fromisoformat(m.tags.get("time", "").replace("Z", "+00:00")).timestamp()
            except (ValueError, OverflowError, OSError):
                s.registered_at = time.time()
        if m.command == "PRIVMSG" and m.prefix == "***!znc@znc.in" and len(m.params) == 2:
            channel, body = m.params
            key = s.key(channel)
            if body in ("Buffer Playback...", "Reprodução de buffer..."):
                s.legacy_playback.add(key)
                return
            if body in ("Playback Complete.", "Reprodução completa."):
                if key in s.legacy_playback:
                    s.legacy_playback.remove(key)
                    self.finish_playback(s, channel)
                return
        if m.command == "BATCH" and m.params:
            token = m.params[0]
            if token.startswith("+") and m.params[1:2] in (("znc.in/playback",), ("chathistory",)):
                s.playback[token[1:]] = set()
                if len(m.params) > 2:
                    s.legacy_playback.discard(s.key(m.params[2]))
            elif token.startswith("-"):
                for name in sorted(s.playback.pop(token[1:], ())):
                    if s.key(name) in s.convs:
                        self.finish_playback(s, name)
            return
        previous = s.incoming
        s.incoming = m
        try:
            self.receive_message(s, pid, m)
        finally:
            s.incoming = previous

    def receive_message(self, s, pid, m):
        a=m.params; typ=m.command; nick=m.nick
        if "!" in m.prefix and "@" in m.prefix:
            for conv in s.convs.values():
                if s.key(nick) in conv.nicks:
                    conv.hosts[s.key(nick)] = "@".join(a[:2]) if typ == "CHGHOST" and len(a) == 2 else m.prefix.split("!", 1)[1]

        directory = self.directories.get(pid)
        if directory and typ in ("321", "322", "323"):
            if typ == "322":
                directory.add(a)
            elif typ == "323":
                directory.finish()
            return
        if directory and directory.pending and typ in ("403", "416", "421", "461", "263") and any(
                param.upper() == "LIST" for param in a[1:]):
            directory.finish(clean_text(a[-1]))
        if typ == "TAGMSG":
            return
        if self.bans and typ.isdigit() and self.bans.receive(s, typ, a):
            return
        # Ignore delayed replies to NAMES, TOPIC or MODE after we left.
        if a and s.departed and typ != "QUIT":
            index = {"353": 2, "366": 1, "331": 1, "332": 1, "333": 1, "324": 1}.get(typ, 0)
            if len(a) > index:
                key = s.key(a[index])
                if typ == "JOIN" and s.key(nick) == s.key(s.nick):
                    s.departed.discard(key)
                elif key in s.departed:
                    return
        if typ == "442" and len(a) >= 2 and s.is_channel(a[1]):
            self.remove_conversation(s, a[1])
        if typ=="001" and a: s.nick=a[0]; self.refresh_controls()
        if typ=="005":
            old_types = (s.chantypes, s.mapping)
            for val in a[1:]:
                if val.startswith("CHANTYPES="): s.chantypes=val.split("=",1)[1]
                if val.startswith("CASEMAPPING="):
                    new=val.split("=",1)[1]
                    if new!=s.mapping:
                        s.mapping=new; s.convs={s.key(c.name):c for c in s.convs.values()}
                s.ranks.configure(val)
            if old_types != (s.chantypes, s.mapping):
                self.regroup(s)
        if typ.isdigit() and len(a) >= 2 and s.whois:
            # Match the oldest request first, including repeated clicks in different channels.
            for lookup in s.whois:
                subject = lookup.server if typ == "402" else lookup.nick
                if s.key(subject) == s.key(a[1]) and lookup.receive(typ, a):
                    if typ in ("318", "401", "402"):
                        self.finish_whois(s, lookup)
                    return
        if typ in ("305", "306", "AWAY"):
            self.receive_away(s, m)
            return
        if typ == "381":
            self.set_oper(s, True)
        if typ in ("MODE", "221") and len(a) >= 2 and s.key(a[0]) == s.key(s.nick):
            adding = True
            oper = False if typ == "221" else s.oper
            for flag in a[1]:
                if flag in "+-":
                    adding = flag == "+"
                elif flag == "o":
                    oper = adding
            if oper != s.oper:
                self.set_oper(s, oper)
        if typ in ("PRIVMSG", "NOTICE") and len(a) >= 2:
            self.receive_text(s, m)
            return
        if typ in ("290", "292", "704", "705", "706"):
            self.add_row(s, HELP, nick or "Servidor", reply_text(typ, a), message_time(m))
            return
        if typ in ("341", "600", "601", "604", "605", "730", "731"):
            self.add_row(s, ALERTS, nick or "Servidor", reply_text(typ, a), message_time(m))
            return
        if typ == "INVITE" and len(a) >= 2:
            self.add_row(s, ALERTS, "•", f"{nick} convidou {a[0]} para {a[1]}", message_time(m))
            return
        if typ == "MODE" and len(a) >= 2 and not s.is_channel(a[0]):
            self.add_row(s, ALERTS, "•", f"{nick} alterou os modos de {a[0]} · {' '.join(a[1:])}", message_time(m))
            return
        if typ == "SNOTICE":
            self.add_row(s, OPER_STATUS if s.oper else ALERTS, nick or "Servidor", f"{typ} {' '.join(a)}")
            return
        if (typ in {"WALLOPS", "GLOBOPS", "LOCOPS", "CHATOPS", "KILL", "ERROR", "263",
                    "381", "382", "221", "008", "249", "243", "219", "386", "387"}
                or (typ == "MODE" and a and not s.is_channel(a[0]))
                or (typ.isdigit() and typ.startswith(("4", "5")))):
            if s.away_pending and len(a) > 1 and a[1].upper() == "AWAY":
                s.away_pending = None
                self.refresh_controls()
            self.add_row(s, ALERTS, nick or "Servidor", reply_text(typ, a), message_time(m))
            return
        if typ=="JOIN" and a:
            ch=a[0]; conv=self.get_conv(s,ch)
            if "!" in m.prefix:
                conv.hosts[s.key(nick)] = m.prefix.split("!", 1)[1]
            conv.nicks[s.key(nick)]=nick; self.add_row(s,ch,"•",f"{nick} entrou", message_time(m))
            if s.key(nick) == s.key(s.nick):
                if not conv.joined:
                    conv.show_join_summary = True
                conv.joined = True
                if self.current[0] == pid:
                    self.open_conv(s, ch)
                if s.client and s.ready:
                    self.request_channel_info(s, conv, "MODE")
                    QTimer.singleShot(1500, self, lambda: self.request_channel_info(s, conv, "TOPIC"))
        elif typ in ("PART", "KICK") and a:
            ch = a[0]
            kick = typ == "KICK"
            if not s.is_channel(ch) or (kick and len(a) < 2):
                return
            person = a[1] if kick else nick
            own = s.key(person) == s.key(s.nick)
            if kick:
                target = "você" if own else person
                text = with_reason(s, nick, f"{nick} removeu {target} de {ch} (KICK)", a[2:])
            else:
                text = with_reason(s, nick, f"{person} saiu de {ch}", a[1:])
            if own:
                self.remove_conversation(s, ch)
                if kick:
                    self.add_row(s, ALERTS, "•", text, message_time(m))
                return
            conv = self.get_conv(s, ch)
            conv.hosts.pop(s.key(person), None)
            conv.nicks.pop(s.key(person), None)
            self.add_row(s, ch, "•", text, message_time(m))
        elif typ == "QUIT":
            key = s.key(nick)
            text = with_reason(s, nick, f"{nick} desconectou", a)
            stamp = message_time(m)
            for conv in list(s.convs.values()):
                conv.hosts.pop(key, None)
                shared = conv.nicks.pop(key, None) is not None
                if shared or (s.key(conv.name) == key and s.group_for(conv.name) == PRIVATE):
                    self.add_row(s, conv.name, "•", text, stamp)
        elif typ=="NICK" and a:
            new=a[0]
            for conv in s.convs.values():
                if s.key(nick) in conv.hosts:
                    conv.hosts[s.key(new)] = conv.hosts.pop(s.key(nick))
                old=conv.nicks.pop(s.key(nick),None)
                if old:
                    prefix=old[:len(old)-len(old.lstrip(s.ranks.prefixes))]
                    conv.nicks[s.key(new)]=prefix+new
                    self.add_row(s,conv.name,"•",f"{nick} agora é {new}", message_time(m))
            if s.key(nick)==s.key(s.nick):s.nick=new
        elif typ=="353" and len(a)>=4:
            conv=self.get_conv(s,a[2])
            if not conv.names_pending: conv.nicks.clear(); conv.names_pending=True
            for entry in a[3].split():
                entry, _, host = entry.partition("!")
                _, member = s.ranks.split(entry)
                if member:
                    conv.nicks[s.key(member)] = entry
                    if host:
                        conv.hosts[s.key(member)] = host
        elif typ=="366" and len(a)>=2:
            conv = self.get_conv(s, a[1])
            if conv.names_pending and conv.show_join_summary:
                conv.show_join_summary = False
                counts = {}
                for entry in conv.nicks.values():
                    prefix, _ = s.ranks.split(entry)
                    rank = prefix or "sem cargo"
                    counts[rank] = counts.get(rank, 0) + 1
                groups = ", ".join(f"{rank} {counts[rank]}" for rank in (*s.ranks.prefixes, "sem cargo") if rank in counts)
                self.add_row(s, conv.name, "•", f"Usuários em {conv.name} · {len(conv.nicks)} no total · {groups}", message_time(m))
            conv.hosts = {k: h for k, h in conv.hosts.items() if k in conv.nicks}
            conv.names_pending = False
        elif typ in ("331", "332", "TOPIC"):
            if typ == "TOPIC" and len(a) >= 2:
                target, topic = a[:2]
            elif typ == "332" and len(a) >= 3:
                target, topic = a[1:3]
            elif typ == "331" and len(a) >= 2:
                target, topic = a[1], ""
            else:
                return
            conv = self.get_conv(s, target)
            changed = not conv.topic_known or conv.topic != topic
            stamp = message_time(m)
            if typ == "TOPIC":
                conv.topic_info = topic_info(nick, stamp) if topic else ""
                text = f"{conv.topic_info} · {topic}" if topic else f"{nick} removeu o tópico"
                self.add_row(s, target, "•", text, stamp)
            elif changed:
                conv.topic_info = ""
                self.add_row(s, target, "•", f"Tópico · {topic}" if topic else "Canal sem tópico", stamp)
            conv.topic, conv.topic_known = topic, True
            if self.current == (pid, conv.name):
                self.display_topic(conv)
        elif typ == "333" and len(a) >= 3:
            conv = s.convs.get(s.key(a[1]))
            if not conv or not conv.topic:
                return
            info = topic_info(a[2], topic_time(a[3]) if len(a) > 3 else None)
            if conv.topic_info != info:
                conv.topic_info = info
                self.add_row(s, conv.name, "•", info, message_time(m))
                if self.current == (pid, conv.name):
                    self.display_topic(conv)
        elif typ == "324" and len(a) >= 3:
            conv = self.get_conv(s, a[1])
            conv.modes = set(a[2].lstrip("+"))
            update_restrictions(conv.restrictions, a[2], snapshot=True)
            if self.active() == (s, conv.name):
                self.display_topic(conv)
        elif typ=="MODE" and a:
            for description in s.ranks.describe(nick, a[0], a[1] if len(a) > 1 else "", a[2:]):
                self.add_row(s, a[0], "•", description, message_time(m))
            if s.is_channel(a[0]) and len(a) > 1:
                conv = self.get_conv(s, a[0])
                for mode, adding, _ in s.ranks.operations(a[1], a[2:]):
                    if mode not in s.ranks.modes + s.ranks.groups[0]:
                        (conv.modes.add if adding else conv.modes.discard)(mode)
                update_restrictions(conv.restrictions, a[1])
                if self.active() == (s, conv.name):
                    self.display_topic(conv)
                refresh = False
                for member, prefix, adding in s.ranks.changes(a[1], a[2:]):
                    key = s.key(member)
                    entry = conv.nicks.get(key, member)
                    conv.nicks[key] = s.ranks.update(entry, prefix, adding)
                    # A server without multi-prefix may have hidden a lower rank.
                    refresh |= not adding
                if refresh and s.client and s.ready:
                    try:s.client.send(f"NAMES {atom(a[0])}")
                    except ValueError:pass
        elif typ not in ("CAP","AUTHENTICATE"):
            self.add_row(s,STATUS,nick or "Servidor",reply_text(typ, a), message_time(m))
        if self.current[0]==pid: self.update_nicks()

    def request_channel_info(self, s, conv, command):
        if not s.ready or not s.client or s.key(s.nick) not in conv.nicks:
            return
        if command == "TOPIC" and conv.topic_known:
            return
        try:
            s.client.send(f"{command} {atom(conv.name)}")
        except ValueError as exc:
            self.statusBar().showMessage(str(exc), 4000)

    def receive_text(self, s, m):
        target, body = m.params[:2]
        nick = m.nick
        if nick and s.ignores(nick):
            return
        notice = m.command == "NOTICE"
        channel = target if s.is_channel(target) else target.lstrip(s.ranks.prefixes)
        is_channel = s.is_channel(channel)
        if is_channel and s.key(channel) in s.departed:
            return
        service = s.is_service(nick)
        stamp = message_time(m)
        ctcp = ctcp_message(body, notice)
        if ctcp:
            self.add_row(s, nick if not is_channel and nick else ALERTS, "•", ctcp, stamp)
            return
        if body.startswith("\x01ACTION ") and body.endswith("\x01"):
            body = "* " + body[8:-1]
        if notice and not service:
            prefix = f"[{channel}] " if is_channel else ""
            operator = s.oper and is_oper_notice(m, oper=s.oper)
            self.add_row(s, OPER_STATUS if operator else ALERTS, nick or "Servidor", prefix + body, stamp)
            return
        if is_channel:
            name = channel
        elif "!" in m.prefix or service:
            name = nick
        else:
            name = STATUS
        highlight = (not notice and name != STATUS and not service and s.key(nick) != s.key(s.nick)
                     and mentions(body, s.nick, s.mapping))
        private = not (is_channel or notice or service or name == STATUS or s.key(nick) == s.key(s.nick))
        self.add_row(s, name, nick or "Servidor", body, stamp, save=not notice,
                     highlight=highlight, private=private)

    def finish_whois(self, s, lookup, timeout=False):
        if lookup not in s.whois:
            return
        s.whois.remove(lookup)
        if timeout:
            lookup.error = "A rede não concluiu o WHOIS a tempo."
        if s.key(lookup.view) in s.convs:
            self.add_row(s, lookup.view, "•", lookup)
            if self.current == (s.profile.id, lookup.view):
                self.subtitle.setText("Informações da rede · visíveis apenas para você")
                self.chat.moveCursor(QTextCursor.MoveOperation.End)
        if self.active()[0] is s:
            self.refresh_controls()

    def send(self,s,line,confirm=True):
        if not s or not s.ready or not s.client:
            QMessageBox.warning(self,"Conexão","Conecte-se primeiro."); return False
        sensitive,impact=classify(line,s.profile.services.values())
        if sensitive and not s.profile.tls:
            QMessageBox.warning(self,"TLS necessário","Comandos de autenticação e serviços exigem uma conexão TLS."); return False
        if confirm and impact:
            if QMessageBox.question(self,"Confirmar comando","Esta ação pode alterar a rede ou os serviços. Confirma o envio?")!=QMessageBox.StandardButton.Yes:return False
        parts = line.split()
        listing = bool(parts and parts[0].upper() == "LIST")
        directory = self.directories.get(s.profile.id)
        if listing and directory and directory.pending:
            directory.show()
            directory.raise_()
            return True
        try:s.client.send(line)
        except ValueError as exc:QMessageBox.warning(self,"Comando",str(exc));return False
        if listing:
            if directory is None:
                directory = ChannelDirectory(self, s)
                self.directories[s.profile.id] = directory
            directory.begin()
        if parts and parts[0].upper() == "QUIT":
            self.disconnected(s)
            return True
        if len(parts) in (2, 3) and parts[0].upper() == "WHOIS":
            for nick in parts[-1].lstrip(":").split(","):
                if not nick:
                    continue
                view = self.open_conv(s, WHOIS + nick)
                if not view.rows:
                    self.subtitle.setText("Consultando a rede…")
                lookup = Whois(nick, view.name, server=parts[1] if len(parts) == 3 else "")
                s.whois.append(lookup)
                QTimer.singleShot(20000, self, lambda item=lookup: self.finish_whois(s, item, timeout=True))
            self.statusBar().showMessage(f"Consultando WHOIS de {parts[-1]}…", 5000)
        return True

    def submit(self):
        s,name=self.active(); text=self.entry.text()
        if not s or not text.strip():return
        text = expand_alias(text, s.profile.aliases, s.nick, name if s.is_channel(name) else "")
        if not text.strip():
            return
        verb, _, argument = text.partition(" ")
        conv = self.get_conv(s, name)
        if verb.lower() == "/visto":
            nick = argument.strip()
            result = s.seen.get(s.key(nick))
            if not result and s.profile.history:
                result = self.history.observed(s.profile.id, nick, s.ranks, s.key)
            self.add_row(s, name, "•", result or "Nenhuma ocorrência local para esse nick.")
            self.entry.clear()
            return
        if verb.lower() in ("/away", "/back"):
            reason = (argument.strip() or "Ausente") if verb.lower() == "/away" else ""
            if self.request_away(s, reason):
                self.entry.clear()
            return
        if text.startswith("/query "):
            self.entry.clear(); self.query(text[7:].strip()); return
        if text.startswith("/clear"):
            conv.sources.clear(); conv.links.clear(); conv.ids.clear(); conv.last_day = ""; conv.rows.clear(); self.render(); self.entry.clear(); return
        if text.startswith("/help"):
            self.add_row(s,name,"•","/join /part /msg /query /notice /me /topic /whois /whos /w /ww /away /back /ctcp /mode /raw /ns /cs /ms /hs /bs /os /gs"); self.entry.clear(); return
        if text.lower().startswith("/topic ") and not can_edit_topic(s, self.get_conv(s, name)):
            self.statusBar().showMessage("Sem permissão para alterar o tópico neste canal.", 4000)
            return
        if informational(name) and not text.startswith("/"):
            self.statusBar().showMessage("Use um comando ou abra uma conversa para escrever.", 4000)
            return
        try:line,dest=command_line(text,"" if informational(name) else name,s.profile.services,
                                   chantypes=s.chantypes,prefixes=s.ranks.prefixes,
                                   quit_message=s.profile.quit_message)
        except ValueError as exc:QMessageBox.warning(self,"Comando",str(exc));return
        if dest and s.is_channel(dest) and conv.private_origin:
            origin = conv.private_origin
            if QMessageBox.question(self, "Texto de privado",
                    f"Esse trecho veio do privado de {origin}. Enviar em {dest}?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        if (self.message_color != 99 and dest and not s.is_service(dest)
                and not classify(line, s.profile.services.values())[0]
                and (not text.startswith("/") or verb.lower() in ("/msg", "/me", "/notice"))):
            header, _, body = line.partition(" :")
            prefix = f"\x03{self.message_color:02d}"
            # Separate a leading comma and digits from the optional IRC background code.
            if re.match(r",\d", body.removeprefix("\x01ACTION ")):
                prefix += "\x02\x02"
            if verb.lower() == "/me":
                line = header + " :\x01ACTION " + prefix + body[8:]
            elif not body.startswith("\x01"):
                line = header + " :" + prefix + body
        tagged = line
        quote = None
        if conv.reply and not text.startswith("/") and not classify(line, s.profile.services.values())[0]:
            nick, excerpt, msgid, source = conv.reply
            quote = (f"{nick} · {excerpt}", source)
            if msgid and "message-tags" in getattr(s.client, "capabilities", set()):
                tagged = f"@+draft/reply={msgid} " + line
            else:
                header, _, body = line.partition(" :")
                tagged = header + " :" + nick + ": " + body
        if self.send(s,tagged):
            conv.reply = ()
            conv.private_origin = ""
            conv.draft = ""
            if self.active() == (s, name):
                self.entry.clear()
                self.display_reply(conv)
            if text.lower().startswith("/ctcp "):
                self.open_conv(s, line.split()[1])
                self.add_row(s, line.split()[1], "•", "Consulta CTCP enviada.")
            sensitive,_=classify(line,s.profile.services.values())
            if dest and not sensitive:
                body=line.partition(" :")[2]
                if body.startswith("\x01ACTION "): body="* "+body[8:-1]
                self.add_row(s,dest,s.nick if s.is_channel(dest) else "Você",body,save=True, outgoing=True)
                if quote:
                    conv.links[id(conv.rows[-1])] = quote
                    self.render()
                self.open_conv(s,dest)

    def toggle_away(self):
        s, _ = self.active()
        if not s or not s.ready:
            return
        if s.away:
            self.request_away(s, "")
            return
        reason, accepted = QInputDialog.getText(
            self, "Away", f"Motivo a anunciar em todos os canais de {s.profile.name}")
        if accepted:
            self.request_away(s, reason.strip() or "Ausente")

    def request_away(self, s, reason):
        if s.away_pending is not None:
            self.statusBar().showMessage("Aguardando confirmação da rede.", 4000)
            return False
        if "\x01" in reason:
            self.statusBar().showMessage("Motivo inválido.", 4000)
            return False
        if reason and reason == s.away:
            return True
        if not self.send(s, "AWAY" + (f" :{reason}" if reason else "")):
            return False
        # A fresh identity lets the timer distinguish two identical requests.
        pending = (reason, object())
        s.away_pending = pending
        def expire():
            if s.away_pending is pending:
                s.away_pending = None
                self.add_row(s, ALERTS, "•", "O servidor não confirmou a mudança de ausência.")
                self.refresh_controls()
        QTimer.singleShot(15000, self, expire)
        self.refresh_controls()
        return True

    def receive_away(self, s, message):
        """Announce confirmed, locally requested changes only, never another user's AWAY."""
        pending = s.away_pending
        if message.command == "AWAY":
            if s.key(message.nick) != s.key(s.nick):
                return
            reason = message.params[0] if message.params else ""
        elif message.command == "306":
            reason = (pending[0] if pending else s.away) or "Ausente"
        else:
            reason = ""
        confirmed = pending is not None and bool(pending[0]) == bool(reason)
        if confirmed:
            s.away_pending = None
        changed = reason != s.away
        s.away = reason
        self.refresh_controls()
        if not changed:
            return
        s.announcement = None
        if not confirmed:
            return
        text = ("está ausente" if reason == "Ausente" else f"está ausente · {reason}") if reason else "está de volta!"
        generation = object()
        s.announcement = generation
        channels = deque(c for c in s.convs.values() if c.joined and s.is_channel(c.name))

        def announce():
            if s.announcement is not generation or not s.ready:
                return
            while channels:
                conv = channels.popleft()
                if not conv.joined or s.convs.get(s.key(conv.name)) is not conv:
                    continue
                try:
                    line, _ = command_line("/me " + text, conv.name)
                    s.client.send(line)
                except ValueError as exc:
                    self.add_row(s, ALERTS, "•", f"Não foi possível avisar {conv.name}. {exc}")
                else:
                    self.add_row(s, conv.name, s.nick, "* " + text, save=True, outgoing=True)
                if channels:
                    QTimer.singleShot(800, self, announce)
                break

        announce()

    def join_channel(self):
        s,_=self.active()
        if not s:return
        ch,ok=QInputDialog.getText(self,"Entrar em canal","Nome do canal (inclua #):")
        if ok and ch:
            try: self.send(s,"JOIN "+atom(ch))
            except ValueError as exc:QMessageBox.warning(self,"Canal",str(exc))

    def show_oper(self, checked=False, *, action="", nick=""):
        s, _ = self.active()
        if not s:
            return
        if action:
            if s.oper:
                self.oper_tools(s, action, nick)
            return
        dialog = OperSettings(self, s)
        dialog.exec()
        dialog.deleteLater()

    def open_alerts(self, s):
        self.open_conv(s, ALERTS)

    def oper_tools(self, s, action="", nick=""):
        current, name = self.active()
        if s.ready:
            if current is not s:
                self.open_alerts(s)
                name = ALERTS
            dialog = CommandDialog(self, s, name, action, nick)
            dialog.exec()
            dialog.deleteLater()

    def open_private(self):
        s, _ = self.active()
        if not s or not s.ready:
            return
        nick, ok = QInputDialog.getText(self, "Abrir PVT", "Nick da pessoa")
        if ok:
            try:
                nick = atom(nick.strip().lstrip(s.ranks.prefixes))
                if s.is_channel(nick) or "," in nick:
                    raise ValueError("Informe apenas um nick.")
            except ValueError as exc:
                QMessageBox.warning(self, "Conversa privada", str(exc))
                return
            self.open_conv(s, nick)
            self.entry.setFocus()

    def show_logs(self):
        if self.sessions or self.history.exists():
            dialog = LogsDialog(self)
            dialog.exec()
            dialog.deleteLater()
            self.refresh_controls()

    def edit_aliases(self):
        s, _ = self.active()
        if not s:
            return
        profile = self.saved_profile(s)
        dialog = AliasDialog(self, profile)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            profile.aliases = s.profile.aliases = dialog.aliases
            self.persist()
        dialog.deleteLater()

    def edit_topic(self):
        s, name = self.active()
        if not s or not s.is_channel(name):
            return
        conv = self.get_conv(s, name)
        if not can_edit_topic(s, conv):
            return
        dialog = TopicDialog(self, name, conv.topic)
        if dialog.exec() == QDialog.DialogCode.Accepted and can_edit_topic(s, conv):
            self.send(s, f"TOPIC {name} :{dialog.input.text()}")
        dialog.deleteLater()

    def whois_private(self):
        _, name = self.active()
        if name and name.startswith(WHOIS):
            self.query(name[len(WHOIS):])

    def query(self,nick):
        s,_=self.active()
        if s and nick:
            try:self.open_conv(s,atom(nick))
            except ValueError:pass

    def edit_services(self):
        s,_=self.active()
        if not s:return
        d=QDialog(self); d.setWindowTitle("Nomes dos serviços"); layout=QVBoxLayout(d); form=QFormLayout(); layout.addLayout(form)
        fields={}
        for key,value in SERVICES.items():
            e=QLineEdit(s.profile.services.get(key,value)); fields[key]=e; form.addRow("/"+key,e)
        b=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        b.accepted.connect(d.accept);b.rejected.connect(d.reject);layout.addWidget(b)
        if d.exec()==QDialog.DialogCode.Accepted:
            try:s.profile.services={k:atom(e.text().strip()) for k,e in fields.items()}
            except ValueError as exc:QMessageBox.warning(self,"Alias",str(exc));return
            self.saved_profile(s).services = s.profile.services
            self.regroup(s)
            self.render()
            self.persist()

    def export_settings(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Exportar redes e canais sem senhas · escolha um arquivo novo",
            "NexusIRC-perfis.json", "Perfis JSON (*.json)",
            options=QFileDialog.Option.DontConfirmOverwrite)
        if not path:
            return
        try:
            export_profiles(self.profiles, path)
        except FileExistsError:
            QMessageBox.warning(self, "Exportar perfis", "O arquivo já existe. Escolha um nome novo.")
        except OSError as exc:
            QMessageBox.warning(self, "Exportar perfis", str(exc))
        else:
            self.statusBar().showMessage("Perfis exportados sem senhas, aliases ou logs.", 5000)

    def show_mentions(self):
        dialog = MentionsDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def manage_list(self, favorites):
        s, _ = self.active()
        if s:
            dialog = NetworkList(self, s, favorites)
            dialog.exec()
            dialog.deleteLater()

    def ignore_action(self, menu, s, nick):
        if (not valid_word(nick) or s.is_service(nick) or s.key(nick) == s.key(s.nick)
                or s.is_channel(nick) or informational(nick)):
            return
        ignored = s.ignores(nick)
        def toggle():
            values = [n for n in s.profile.ignored if s.key(n) != s.key(nick)]
            if not ignored:
                values.append(nick)
            update_list(self, s, "ignored", values)
        menu.addAction("Deixar de ignorar" if ignored else "Ignorar nick", toggle)

    def hidden_event(self, s, conv, row):
        kind = conv.sources.get(id(row), ("", ""))[0]
        return kind in self.saved_profile(s).event_filters.get(s.key(conv.name), ())

    def set_event_filter(self, s, name, kind, hide):
        profile = self.saved_profile(s)
        key = s.key(name)
        kinds = set(profile.event_filters.get(key, ()))
        if hide:
            kinds.add(kind)
        else:
            kinds.discard(kind)
        profile.event_filters[key] = sorted(kinds)
        self.persist()
        self.render()

    def channel_actions(self, menu, s, name):
        if not valid_word(name) or ":" in name:
            return
        saved = self.saved_profile(s)
        mute = menu.addMenu("Silenciar canal")
        for label, mentions_ok in (("1 hora · tudo", False), ("1 hora · permitir menções", True)):
            mute.addAction(label, lambda checked=False, ok=mentions_ok: s.muted.update({s.key(name): (time.time()+3600, ok)}))
        if s.muted.get(s.key(name), (0,))[0] > time.time():
            mute.addAction("Reativar agora", lambda: s.muted.pop(s.key(name), None))
        menu.addAction("Histórico de moderação…", lambda: searchable(self, f"Moderação · {name}",
                       self.history.moderation(s.profile.id, s.key(name)) + list(reversed(s.moderation.get(s.key(name), ())))))
        menu.addAction("Inspecionar modos…", lambda: self.inspect_modes(s, name))
        filters = menu.addMenu("Ocultar eventos")
        for kind, label in (("JOIN","Entradas"), ("PART","Saídas do canal"), ("QUIT","Desconexões"), ("MODE","Modos"), ("NICK","Trocas de nick"), ("KICK","Kicks")):
            action = filters.addAction(label)
            action.setCheckable(True)
            action.setChecked(kind in saved.event_filters.get(s.key(name), ()))
            action.toggled.connect(lambda checked, k=kind: self.set_event_filter(s, name, k, checked))
        favorite = any(s.key(name) == s.key(ch) for ch in saved.favorites)
        def toggle():
            values = [ch for ch in saved.favorites if s.key(ch) != s.key(name)]
            if not favorite:
                values.append(name)
            update_list(self, s, "favorites", values)
            if not favorite:
                self.statusBar().showMessage("Canal salvo. Ajuste a entrada automática em Configurações → Favoritos.", 6000)
        menu.addAction("Remover dos favoritos" if favorite else "Adicionar aos favoritos", toggle)
        conv = s.convs.get(s.key(name))
        if can_manage_bans(s, conv):
            menu.addAction("Banimentos…", lambda: self.manage_bans(s, conv))

    def manage_bans(self, s, conv):
        if not can_manage_bans(s, conv) or self.bans:
            return
        self.bans = BansDialog(self, s, conv)
        try:
            self.bans.reload()
            self.bans.exec()
        finally:
            self.bans.deleteLater()
            self.bans = None

    def can_share(self, s, name):
        if (not s or not s.ready or not name or informational(name) or s.is_service(name)
                or "," in name or name.startswith(("$", ":")) or any(c.isspace() for c in name)):
            return False
        conv = s.convs.get(s.key(name))
        return bool(conv and (not s.is_channel(name) or conv.joined))

    def share_actions(self, menu, s, name):
        if not self.can_share(s, name):
            return
        menu.addSeparator()
        for label, make_text, icon in (
                ("Oferecer NexusIRC…", client_message, "chat"),
                ("Informações da máquina…", system_message, "pulse")):
            action = menu.addAction(label, lambda checked=False, make=make_text: self.share(s, name, make()))
            action.setIcon(symbol(icon, self.dark))
        menu.addSeparator()

    def share(self, s, name, message):
        if not self.can_share(s, name):
            return
        token = s.token
        prompt = f"Enviar para {escape(name)} na rede {escape(s.profile.name)}?<br><br>"
        if QMessageBox.question(self, "Compartilhar na conversa",
                                prompt + escape(clean_text(message).strip()),
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        if (self.sessions.get(s.profile.id) is not s or s.token is not token
                or not self.can_share(s, name)):
            return
        if self.send(s, f"PRIVMSG {name} :{message}"):
            sender = s.nick if s.is_channel(name) else "Você"
            self.add_row(s, name, sender, message, save=True, outgoing=True)

    def tree_menu(self,pos):
        item=self.tree.itemAt(pos)
        if not item or not item.data(0, ROLE):return
        self.tree.setCurrentItem(item);s,name=self.active()
        menu=QMenu(self)
        if name == STATUS:
            menu.addAction("Conectar", self.connect_current).setEnabled(not s.running())
            menu.addAction("Editar perfil…", self.edit_profile)
            menu.addAction("IRCop…", self.show_oper)
            menu.addAction("Desconectar", self.disconnect_current).setEnabled(s.running())
            menu.addSeparator()
            menu.addAction("Remover rede…", lambda: self.remove_network(s))
        elif s.is_channel(name):
            self.channel_actions(menu, s, name)
            if s.ready:
                menu.addAction("Abrir PVT…", self.open_private)
            if can_edit_topic(s, self.get_conv(s, name)):
                menu.addAction("Alterar tópico…", self.edit_topic)
        elif name == OPER_STATUS:
            menu.addAction("IRCop…", self.show_oper)
        elif name.startswith(WHOIS):
            menu.addAction("Abrir PVT", self.whois_private)
        elif not informational(name) and s.ready:
            menu.addAction("WHOIS", lambda: self.send(s, f"WHOIS {name}"))
            self.ignore_action(menu, s, name)
        if name!=STATUS:
            self.share_actions(menu, s, name)
            def close_conv():
                if name.startswith(tuple(s.chantypes)) and s.ready:
                    self.send(s,f"PART {name}"); return
                self.remove_conversation(s, name)
            menu.addAction("Sair do canal" if s.is_channel(name) else "Fechar conversa", close_conv)
        menu_icons(menu, self.dark)
        menu.exec(self.tree.viewport().mapToGlobal(pos))
        menu.deleteLater()

    @staticmethod
    def link_nick(url):
        if url.scheme() != "nick":
            return ""
        try:
            return atom(url.path(QUrl.ComponentFormattingOption.FullyDecoded))
        except ValueError:
            return ""

    def chat_link_clicked(self, url):
        s, name = self.active()
        if url.scheme() == "modes" and s and s.is_channel(name):
            self.inspect_modes(s, name)
        elif url.scheme() == "jump":
            self.jump_to_source(url.path())
        elif url.scheme() == "raw":
            self.show_original(url)
        elif url.scheme() == "channel" and s:
            ch = url.path(QUrl.ComponentFormattingOption.FullyDecoded)
            if s.is_channel(ch) and valid_word(ch) and not any(c in ch for c in ",:"):
                conv = s.convs.get(s.key(ch))
                if conv and conv.joined:
                    self.open_conv(s, conv.name)
                elif s.ready:
                    self.send(s, "JOIN " + atom(ch))
        elif url.scheme() == "nick":
            self.chat_nick_clicked(url)
        else:
            self.open_external_link(url)

    def open_external_link(self, value):
        url = web_url(value)
        if not url:
            return
        destination = url.toString(QUrl.ComponentFormattingOption.FullyEncoded)
        if confirm_link(self, url.host(), destination) and not QDesktopServices.openUrl(url):
            QMessageBox.warning(self, "Link externo", "Não foi possível abrir o navegador.")

    def chat_nick_clicked(self, url):
        s, name = self.active()
        nick = self.link_nick(url)
        if s and s.is_channel(name) and nick:
            self.send(s, f"WHOIS {nick}")

    def show_original(self, url):
        s, name = self.active()
        if not s or not url.path().isdigit():
            return
        source = int(url.path())
        raw = next((line for _, line, key in self.get_conv(s, name).sources.values() if key == source), None)
        if raw:
            box = QMessageBox(self)
            box.setWindowTitle("Linha IRC original")
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setText(raw)
            box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box.exec()

    def chat_menu(self, pos):
        nick = self.link_nick(QUrl(self.chat.anchorAt(pos)))
        screen_pos = self.chat.viewport().mapToGlobal(pos)
        if nick:
            self.show_nick_menu(nick, screen_pos)
        else:
            menu = self.chat.createStandardContextMenu(pos)
            block = self.chat.cursorForPosition(pos).block()
            it = block.begin()
            while not it.atEnd():
                url = QUrl(it.fragment().charFormat().anchorHref())
                if url.scheme() == "raw":
                    if self.reply_target(url):
                        menu.addAction("Responder", lambda checked=False, u=url: self.start_reply(u))
                    menu.addAction("Ver linha IRC original…", lambda checked=False, u=url: self.show_original(u))
                    break
                it += 1
            s, name = self.active()
            if s and s.is_channel(name):
                self.channel_actions(menu, s, name)
            elif s and name:
                self.ignore_action(menu, s, name)
            self.share_actions(menu, s, name)
            menu_icons(menu, self.dark)
            menu.exec(screen_pos)
            menu.deleteLater()

    def nick_menu(self,pos):
        item = self.nicks.itemAt(pos)
        if item:
            self.show_nick_menu(item.data(ROLE), self.nicks.viewport().mapToGlobal(pos))

    def show_nick_menu(self, nick, screen_pos):
        s, name = self.active()
        if not s or not nick:
            return
        menu = self.build_nick_menu(s, name, nick)
        menu_icons(menu, self.dark)
        menu.exec(screen_pos)
        menu.deleteLater()

    def build_nick_menu(self, s, name, nick):
        menu = QMenu(self)
        menu.addAction("Abrir PVT", lambda: self.query(nick))
        menu.addAction("Copiar nick", lambda: QApplication.clipboard().setText(nick))
        self.ignore_action(menu, s, nick)
        if not s.ready:
            return menu
        menu.addAction("WHOIS", lambda: self.send(s, f"WHOIS {nick}"))
        menu.addAction("Ver ficha…", lambda: self.user_card(s, nick))
        menu.addAction("WHOIS detalhado", lambda: self.send(s, f"WHOIS {nick} {nick}"))
        if s.key(nick) != s.key(s.nick):
            ctcp = menu.addMenu("CTCP")
            for command in CTCP_COMMANDS:
                ctcp.addAction(command, lambda checked=False, cmd=command: self.send_ctcp(s, nick, cmd))
        if s.is_channel(name):
            conv = self.get_conv(s, name)
            for services in (False, True):
                actions = member_actions(s, conv, nick, services=services)
                if not actions:
                    continue
                sub = menu.addMenu("Services" if services else "IRCd")
                if services and not s.profile.tls:
                    sub.setEnabled(False)
                    sub.setTitle("Services (requer TLS)")
                for action, label in actions.items():
                    sub.addAction(label, lambda checked=False, key=action, via=services:
                                  self.apply_member_action(s, conv, nick, key, via))
        if s.oper:
            oper = menu.addMenu("IRCop")
            for command in ("CHGHOST", "CHGIDENT", "CHGNAME", "SAJOIN", "SAPART", "TEMPSHUN", "KILL", "GLINE", "KLINE", "SHUN", "ZLINE", "GZLINE"):
                oper.addAction(command + "…", lambda checked=False, cmd=command:
                               self.show_oper(action=cmd, nick=nick))
        return menu

    def send_ctcp(self, s, nick, command):
        try:
            line = ctcp_request(nick, command)
        except ValueError as exc:
            self.statusBar().showMessage(str(exc), 4000)
            return
        if self.send(s, line):
            self.open_conv(s, nick)
            self.add_row(s, nick, "•", f"Consulta CTCP {command} enviada.")

    def apply_member_action(self, s, conv, nick, action, services):
        def available():
            return member_actions(s, conv, nick, services=services)
        if action not in available():
            return
        token = s.token
        service = s.profile.services.get("cs", SERVICES["cs"]) if services else None
        via = service or "IRCd"
        argument = ""
        if action in ("KICK", "BAN", "+b"):
            mask = action == "+b"
            argument, ok = QInputDialog.getText(self, available()[action],
                "Máscara de banimento" if mask else f"Motivo para remover {nick} (opcional)",
                text=nick+"!*@*" if mask else "")
            if not ok:
                return
        try:
            line = member_command(conv.name, nick, action, argument.strip(), service)
            pack(line)
        except ValueError as exc:
            QMessageBox.warning(self, "Comando", str(exc))
            return
        if QMessageBox.question(self, f"Confirmar via {via}",
                                f"Enviar o comando a seguir?\n{line}" + ("\n" + mask_preview(s, conv, argument.strip()) if action == "+b" else "")) != QMessageBox.StandardButton.Yes:
            return
        if s.token is not token or action not in available():
            self.statusBar().showMessage("O acesso ou a lista de usuários mudou. Abra o menu novamente.", 5000)
            return
        self.send(s, line, confirm=False)

    def quick_search(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Buscar rede ou conversa")
        layout = QVBoxLayout(dialog)
        term = QLineEdit()
        term.setPlaceholderText("Nome da rede, canal ou nick")
        layout.addWidget(term)
        results = QListWidget()
        layout.addWidget(results)
        def refresh():
            results.clear()
            for s in self.sessions.values():
                names = {s.key(STATUS): STATUS}
                for conv in s.convs.values():
                    names[s.key(conv.name)] = conv.name
                    if term.text() and conv.joined:
                        for entry in conv.nicks.values():
                            nick = s.ranks.split(entry)[1]
                            names.setdefault(s.key(nick), nick)
                for name in names.values():
                    label = s.profile.name if name == STATUS else f"{s.profile.name} · {name}"
                    if term.text().casefold() in label.casefold():
                        item = QListWidgetItem(label, results)
                        item.setData(ROLE, (s.profile.id, name))
            results.setCurrentRow(0)
        term.textChanged.connect(refresh)
        term.returnPressed.connect(dialog.accept)
        results.itemActivated.connect(dialog.accept)
        refresh()
        if dialog.exec() and results.currentItem():
            pid, name = results.currentItem().data(ROLE)
            if pid in self.sessions:
                self.open_conv(self.sessions[pid], name)
        dialog.deleteLater()

    def find_message(self):
        text,ok=QInputDialog.getText(self,"Pesquisar conversa","Buscar no conteúdo carregado:")
        if ok and text:
            if not self.chat.find(text):
                self.chat.moveCursor(QTextCursor.MoveOperation.Start)
                if not self.chat.find(text):self.statusBar().showMessage("Nenhuma ocorrência.",4000)

    def closeEvent(self,event):
        self.updates.close()
        if self.badge_count:
            update_dock(0)
            QApplication.setWindowIcon(QIcon(ICON))
        clients = []
        for s in self.sessions.values():
            if s.client:
                s.client.stop(s.profile.quit_message)
                clients.append(s.client)
        # Let all networks send QUIT in parallel before the daemon threads exit.
        deadline = time.monotonic() + 0.8
        for client in clients:
            if client.thread:
                client.thread.join(max(0, deadline - time.monotonic()))
        self.history.close()
        event.accept()

def main():
    app=QApplication(sys.argv)
    app.setApplicationName("NexusIRC")
    app.setDesktopFileName("nexusirc")
    app.setWindowIcon(QIcon(ICON))
    app.setStyle("Fusion")
    app.setStyleSheet(DARK)
    window=MainWindow(); window.show()
    window.setup_first_run()
    window.updates.start()
    sys.exit(app.exec())
