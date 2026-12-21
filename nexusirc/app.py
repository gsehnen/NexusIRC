"""NexusIRC Qt desktop UI."""
import sqlite3
import sys
import time
from dataclasses import dataclass, field, replace
from collections import deque
from datetime import datetime
from html import escape
from urllib.parse import quote
from PySide6.QtCore import Qt, QObject, Signal, QTimer, QStringListModel, QUrl, QEvent
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QTextCursor, QIcon
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QVBoxLayout, QHBoxLayout, QSplitter,
    QLabel, QPushButton, QTreeWidgetItem, QListWidget, QLineEdit, QTextBrowser,
    QDialog, QFormLayout, QDialogButtonBox, QSpinBox, QCheckBox, QComboBox, QMessageBox,
    QInputDialog, QMenu, QSystemTrayIcon, QCompleter, QListWidgetItem
)
from . import __version__
from .config import Profile, History, load_profiles, save_profiles
from .network import IRCConnection
from .protocol import ChannelModes, command_line, clean_text, fold, atom, pack, SERVICES, DEFAULT_QUIT
from .catalog import OPER_CATALOG, classify
from .protocol import CTCP_COMMANDS, ctcp_message, ctcp_request, is_oper_notice, mentions
from .channel import can_edit_topic, member_actions, member_command, update_restrictions
from .aliases import AliasDialog, expand_alias
from .logs import LogsDialog
from .theme import DARK, LIGHT, nick_style
from .formatting import TOKEN, render as render_formatting
from .richtext import IrcLineEdit, TopicDialog, label_html
from .icons import ICON, TOOLBAR_ICON_SIZE, app_icon, symbol, menu_icons, update_dock
from .sidebar import ConversationTree, ConversationGroup, GENERAL, BOTS, CHANNELS, PRIVATE, GROUPS, UNREAD_ROLE
from .auth import KeyringError, OperSettings, forget_profile, secret, secret_id
from .whois import Whois
from .updates import UpdatesDialog

ROLE = Qt.ItemDataRole.UserRole
STATUS = "• Servidor"
ALERTS = "• Avisos"
OPER_STATUS = "• IRCop"
WHOIS = "WHOIS · "
CHAN = "#&+!"

def informational(name):
    return name in (STATUS, ALERTS, OPER_STATUS) or name.startswith(WHOIS)

class Bridge(QObject):
    message = Signal(str, object, object)
    status = Signal(str, object, str, bool)

@dataclass
class Conversation:
    name: str
    item: object
    rows: deque = field(default_factory=lambda: deque(maxlen=600))
    nicks: dict = field(default_factory=dict)
    topic: str = ""
    unread: int = 0
    names_pending: bool = False
    mentioned: bool = False
    attention: int = 0
    joined: bool = False
    topic_known: bool = False
    restrictions: set = field(default_factory=lambda: {"t"})

    def leave(self):
        self.joined = False
        self.nicks.clear()
        self.names_pending = False
        self.topic_known = False
        self.topic = ""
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
    mapping: str = "rfc1459"
    chantypes: str = CHAN
    ranks: ChannelModes = field(default_factory=ChannelModes)
    whois: list[Whois] = field(default_factory=list)
    logs: deque = field(default_factory=lambda: deque(maxlen=2000))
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

    def group_for(self, name):
        if name in (ALERTS, OPER_STATUS):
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

class ProfileDialog(QDialog):
    def __init__(self, parent=None, profile=None):
        super().__init__(parent)
        self.setWindowTitle("Configuração de rede")
        self.resize(600, 690)
        self.old = profile or Profile()
        p = self.old
        layout = QVBoxLayout(self)
        heading=QLabel("Editar perfil" if profile else "Nova rede"); heading.setObjectName("heading"); layout.addWidget(heading)
        layout.addWidget(muted("Salve o perfil e use Conectar. As alterações de conexão valem a partir da próxima conexão."))
        form = QFormLayout(); layout.addLayout(form)
        self.fields = {}
        for key, label in [("name","Nome da rede"),("host","Host"),("nick","Nickname"),("user","Ident / usuário"),
                           ("realname","Nome real"),("channels","Canais ao conectar"),("sasl_user","Conta SASL"),
                           ("quit_message","Mensagem de saída")]:
            e = QLineEdit(str(getattr(p,key))); form.addRow(label,e); self.fields[key]=e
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
        self.fields["quit_message"].setPlaceholderText(DEFAULT_QUIT)
        self.fields["quit_message"].setToolTip("Mensagem pública de QUIT. Deixe em branco para usar a despedida padrão.")
        self.port=QSpinBox(); self.port.setRange(1,65535); self.port.setValue(p.port); form.addRow("Porta",self.port)
        self.tls=QCheckBox("Conectar com TLS e validar certificado"); self.tls.setChecked(p.tls); form.addRow("Segurança",self.tls)
        self.ask_pass = QCheckBox("Pedir senha PASS / ZNC ao conectar")
        self.ask_pass.setChecked(p.ask_pass)
        form.addRow(self.ask_pass)
        self.reconnect=QCheckBox("Reconectar automaticamente"); self.reconnect.setChecked(p.reconnect); form.addRow(self.reconnect)
        self.history=QCheckBox("Guardar logs de canais e privados neste computador"); self.history.setChecked(p.history); form.addRow(self.history)
        box=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        box.button(QDialogButtonBox.StandardButton.Save).setText("Salvar")
        box.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        box.accepted.connect(self.validate); box.rejected.connect(self.reject); layout.addWidget(box)
        self.result_profile=None

    def validate(self):
        values={k:e.text().strip() for k,e in self.fields.items()}
        try:
            for k in ("name","host","nick","user"):
                if not values[k]: raise ValueError(f"Preencha {k}.")
            atom(values["nick"]); atom(values["user"])
            if any(c.isspace() for c in values["host"]): raise ValueError("Host inválido.")
            if not self.tls.isChecked() and (self.ask_pass.isChecked() or values["sasl_user"] or self.nick_password.text()):
                raise ValueError("Senhas exigem TLS.")
            values["quit_message"] = values["quit_message"] or DEFAULT_QUIT
            for line in [f"NICK {values['nick']}",f"USER {values['user']} 0 * :{values['realname']}",
                         f"QUIT :{values['quit_message']}"]:
                pack(line)
            p=replace(self.old,**values,ask_pass=self.ask_pass.isChecked(),port=self.port.value(),tls=self.tls.isChecked(),reconnect=self.reconnect.isChecked(),history=self.history.isChecked())
            if self.forget_nick.isChecked():
                secret(self.old, "nick", "")
                p.identify_nick = False
            elif self.nick_password.text():
                pack(f"PRIVMSG {atom(p.services['ns'])} :IDENTIFY {self.nick_password.text()}")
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
        form.addRow(muted(f"{profile.host}:{profile.port} · As senhas não serão salvas."))
        self.password = QLineEdit()
        self.sasl = QLineEdit()
        for field in (self.password, self.sasl):
            field.setEchoMode(QLineEdit.EchoMode.Password)
        if ask_pass:
            self.password.setPlaceholderText("Senha ou usuário/rede:senha")
            form.addRow("PASS / ZNC", self.password)
        if profile.sasl_user:
            form.addRow(f"SASL ({profile.sasl_user})", self.sasl)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        connect = box.button(QDialogButtonBox.StandardButton.Ok)
        connect.setText("Conectar")
        connect.setIcon(symbol("power", parent.dark))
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
        self.bridge=Bridge()
        self.bridge.message.connect(self.on_message)
        self.bridge.status.connect(self.on_status)
        self.current=(None,None)
        self.dark=True
        self.badge_count = 0
        self.completion=QCompleter(self); self.completion.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.nick_model=QStringListModel(self); self.completion.setModel(self.nick_model)
        outer=QWidget(); self.setCentralWidget(outer); main=QVBoxLayout(outer); main.setContentsMargins(14,14,14,8); main.setSpacing(12)
        top=QHBoxLayout()
        top.setSpacing(7)
        brand=QLabel("NexusIRC"); brand.setObjectName("brand"); top.addWidget(brand)
        top.addStretch()
        self.new_btn=button("Nova rede",self.new_network,True); top.addWidget(self.new_btn)
        self.connect_btn=button("Conectar",self.connect_current); top.addWidget(self.connect_btn)
        self.disconnect_btn=button("Desconectar",self.disconnect_current); top.addWidget(self.disconnect_btn)
        self.join_btn=button("Entrar em canal",self.join_channel); top.addWidget(self.join_btn)
        self.query_btn=button("Abrir PVT",self.open_private); top.addWidget(self.query_btn)
        self.away_btn=button("Away",self.toggle_away); top.addWidget(self.away_btn)
        self.logs_btn = button("Logs", self.show_logs)
        top.addWidget(self.logs_btn)
        settings = QPushButton("Configurações")
        self.settings = QMenu(settings)
        self.edit_action = self.settings.addAction("Editar perfil…", self.edit_profile)
        self.alias_action = self.settings.addAction("Aliases…", self.edit_aliases)
        self.services_action = self.settings.addAction("Nomes dos serviços…", self.edit_services)
        self.oper_action = self.settings.addAction("IRCop…", self.show_oper)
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
        self.subtitle.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        h.addWidget(self.subtitle); c.addWidget(header)
        self.chat=QTextBrowser(); self.chat.setOpenExternalLinks(False); self.chat.setOpenLinks(False); c.addWidget(self.chat,1)
        self.chat.anchorClicked.connect(self.chat_nick_clicked)
        self.chat.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.chat.customContextMenuRequested.connect(self.chat_menu)
        self.preview = QLabel()
        self.preview.setTextFormat(Qt.TextFormat.RichText)
        self.preview.setWordWrap(True)
        self.preview.setMaximumHeight(72)
        self.preview.hide()
        c.addWidget(self.preview)
        footer=QHBoxLayout(); self.entry=IrcLineEdit(); self.entry.setPlaceholderText("Mensagem ou /comando"); self.entry.returnPressed.connect(self.submit)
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
        QShortcut(QKeySequence("Ctrl+F"),self).activated.connect(self.find_message)
        QShortcut(QKeySequence("Ctrl+Return"),self).activated.connect(self.submit)
        for p in self.profiles: self.add_profile(p)
        if self.profiles:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self.refresh_controls()
        if not self.profiles:
            self.welcome()

    def welcome(self):
        self.heading.setText("Bem-vindo ao NexusIRC")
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
        if s.running():
            return
        profile = self.saved_profile(s)
        password = sasl = ""
        if not profile.tls and QMessageBox.question(
                self, "Conexão sem TLS", "O tráfego ficará em texto aberto. Continuar?"
        ) != QMessageBox.StandardButton.Yes:
            return
        if profile.ask_pass or profile.sasl_user:
            dialog = CredentialsDialog(self, profile, profile.ask_pass)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            password, sasl = dialog.password.text(), dialog.sasl.text()
            if profile.sasl_user and not sasl:
                QMessageBox.warning(self, "SASL", "Informe a senha SASL.")
                return
        s.profile, s.nick = profile, profile.nick
        self.start(s, password, sasl)

    def start(self,s,password,sasl):
        profile = replace(s.profile, services=dict(s.profile.services))
        try:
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
                               nick_password=nick_password, oper_password=oper_password)
        s.client.start(); self.refresh_controls()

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
                try: conv.rows.extend(self.history.last(s.profile.id,key))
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

    def selection(self,current,previous):
        if not current: return
        value=current.data(0,ROLE)
        if not value: return
        self.current=tuple(value); s,name=self.active(); conv=self.get_conv(s,name)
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

    def add_row(self, s, name, sender, body, stamp=None, save=False, highlight=False, private=False, outgoing=False):
        conv = self.get_conv(s, name)
        stamp = stamp or datetime.now().strftime("%d/%m/%Y %H:%M")
        sender = clean_text(sender)
        if s.is_channel(name) and sender != "•":
            prefix, _ = s.ranks.split(conv.nicks.get(s.key(sender), sender))
            sender = prefix + sender
        row = (stamp[-5:], sender, body, highlight)
        conv.rows.append(row)
        if save and self.history_allowed(s, name):
            key = s.key(name)
            saved = False
            if s.profile.history:
                try:
                    self.history.add(s.profile.id, key, stamp, sender, body)
                    saved = True
                except Exception:
                    self.statusBar().showMessage("Falha ao gravar histórico.")
            if not saved:
                s.logs.append((stamp, key, sender, body))
        selected = self.current == (s.profile.id, conv.name)
        if selected:
            self.append_html(*row)
        if outgoing:
            return
        if not selected or self.isMinimized() or not self.isActiveWindow():
            conv.unread += 1
            if highlight or private:
                conv.mentioned = True
                conv.attention += 1
                self.update_badge()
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

    def preview_message(self, text):
        # Don't echo passwords or arbitrary commands into a second widget.
        if TOKEN.search(text) and (not text.lstrip().startswith("/") or text.startswith(("/me ", "/topic "))):
            self.preview.setText("<b>Prévia</b> &nbsp; " + label_html(self.preview, text))
            self.preview.show()
        else:
            self.preview.clear()
            self.preview.hide()

    def row_html(self,stamp,sender,body,highlight=False):
        s, name = self.active()
        text_color="#dce4f0" if self.dark else "#233147"
        muted_color = "#94a3b8" if self.dark else "#59697e"
        accent = "#b3baff" if self.dark else "#4650b8"
        time = f'<span style="color:{muted_color};font-size:11px">{escape(stamp)}</span>'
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
        return (f'<p style="{style}margin:5px 0"><span style="{style}">{time}&nbsp;&nbsp;{author}&nbsp;&nbsp;'
                f'<span style="color:{text_color}">{self.format_text(body, background)}</span></span></p>')

    def append_html(self,*row):
        bar=self.chat.verticalScrollBar(); bottom=bar.maximum()-bar.value()<50
        self.chat.append(self.row_html(*row))
        if bottom: bar.setValue(bar.maximum())

    def format_text(self, text, background=None):
        return render_formatting(text, foreground="#dce4f0" if self.dark else "#233147",
                                 background=background or ("#101520" if self.dark else "#ffffff"))

    def display_topic(self, conv):
        if TOKEN.search(conv.topic):
            self.subtitle.setTextFormat(Qt.TextFormat.RichText)
            self.subtitle.setText(label_html(self.subtitle, conv.topic))
        else:
            self.subtitle.setTextFormat(Qt.TextFormat.PlainText)
            self.subtitle.setText(conv.topic or ("Canal sem tópico" if conv.topic_known else "Tópico indisponível"))

    def render(self):
        s,name=self.active()
        if not s:return
        conv=self.get_conv(s,name)
        self.heading.setText(s.profile.name if name==STATUS else name.removeprefix("• "))
        self.subtitle.setTextFormat(Qt.TextFormat.PlainText)
        if s.is_channel(name):
            self.display_topic(conv)
        elif name == STATUS:
            self.subtitle.setText(f"{s.profile.host}:{s.profile.port}")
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
        self.chat.setHtml("".join(self.row_html(*row) for row in conv.rows))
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
        for action in (self.edit_action, self.alias_action, self.services_action):
            action.setEnabled(bool(s))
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
            s.away = ""
            s.away_pending = s.announcement = None
            self.set_oper(s, False)
            s.whois.clear()
            for conv in s.convs.values():
                conv.leave()
        s.item.setText(0,s.profile.name+("  · online" if ready else "  · offline"))
        self.add_row(s,STATUS,"•",status)
        if self.current[0]==pid:
            self.refresh_controls(); self.update_nicks()
            if not ready: QTimer.singleShot(300,self.refresh_controls)

    def on_message(self,pid,token,m):
        s=self.sessions.get(pid)
        if not s or s.token is not token:return
        a=m.params; typ=m.command; nick=m.nick
        if typ == "TAGMSG":
            return
        # Ignore delayed replies to NAMES, TOPIC or MODE after we left.
        if a and s.departed:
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
            self.add_row(s, ALERTS, nick or "Servidor", f"{typ} {' '.join(a)}")
            return
        if typ=="JOIN" and a:
            ch=a[0]; conv=self.get_conv(s,ch)
            conv.nicks[s.key(nick)]=nick; self.add_row(s,ch,"•",f"{nick} entrou")
            if s.key(nick) == s.key(s.nick):
                conv.joined = True
                if self.current[0] == pid:
                    self.open_conv(s, ch)
                if s.client and s.ready:
                    self.request_channel_info(s, conv, "MODE")
                    QTimer.singleShot(1500, self, lambda: self.request_channel_info(s, conv, "TOPIC"))
        elif typ in ("PART","KICK") and a:
            ch=a[0]; person=a[1] if typ=="KICK" and len(a)>1 else nick
            if s.key(person) == s.key(s.nick):
                self.remove_conversation(s, ch)
                if typ == "KICK":
                    reason = a[2] if len(a) > 2 else ""
                    self.add_row(s, ALERTS, "•", f"{nick} removeu você de {ch} · {reason}")
                return
            conv=self.get_conv(s,ch); conv.nicks.pop(s.key(person),None)
            self.add_row(s,ch,"•",f"{person} saiu" if typ=="PART" else f"{person} removido por {nick}")
        elif typ=="QUIT":
            for conv in list(s.convs.values()):
                if conv.nicks.pop(s.key(nick),None):self.add_row(s,conv.name,"•",f"{nick} desconectou")
        elif typ=="NICK" and a:
            new=a[0]
            for conv in s.convs.values():
                old=conv.nicks.pop(s.key(nick),None)
                if old:
                    prefix=old[:len(old)-len(old.lstrip(s.ranks.prefixes))]
                    conv.nicks[s.key(new)]=prefix+new
                    self.add_row(s,conv.name,"•",f"{nick} agora é {new}")
            if s.key(nick)==s.key(s.nick):s.nick=new
        elif typ=="353" and len(a)>=4:
            conv=self.get_conv(s,a[2])
            if not conv.names_pending: conv.nicks.clear(); conv.names_pending=True
            for entry in a[3].split():
                entry = entry.split("!", 1)[0]
                _, member = s.ranks.split(entry)
                if member:
                    conv.nicks[s.key(member)] = entry
        elif typ=="366" and len(a)>=2:
            self.get_conv(s,a[1]).names_pending=False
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
            if not conv.topic_known or conv.topic != topic:
                label = f"{nick} alterou o tópico" if typ == "TOPIC" else "Tópico"
                self.add_row(s, target, "•", f"{label} · {topic}" if topic else "Canal sem tópico")
            conv.topic, conv.topic_known = topic, True
            if self.current == (pid, conv.name):
                self.display_topic(conv)
        elif typ == "333" and len(a) >= 3:
            conv = self.get_conv(s, a[1])
            self.add_row(s, conv.name, "•", f"Tópico definido por {clean_text(a[2]).split('!')[0]}")
        elif typ == "324" and len(a) >= 3:
            conv = self.get_conv(s, a[1])
            update_restrictions(conv.restrictions, a[2], snapshot=True)
        elif typ=="MODE" and a:
            self.add_row(s,a[0],"•",f"{nick} MODE {' '.join(a)}")
            if s.is_channel(a[0]) and len(a) > 1:
                conv = self.get_conv(s, a[0])
                update_restrictions(conv.restrictions, a[1])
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
            self.add_row(s,STATUS,nick or "Servidor",f"{typ} {' '.join(a)}")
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
        notice = m.command == "NOTICE"
        channel = target if s.is_channel(target) else target.lstrip(s.ranks.prefixes)
        is_channel = s.is_channel(channel)
        if is_channel and s.key(channel) in s.departed:
            return
        service = s.is_service(nick)
        stamp = None
        if m.tags.get("time"):
            try:
                stamp = datetime.fromisoformat(m.tags["time"].replace("Z", "+00:00")).astimezone().strftime("%d/%m/%Y %H:%M")
            except ValueError:
                pass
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
        try:s.client.send(line)
        except ValueError as exc:QMessageBox.warning(self,"Comando",str(exc));return False
        parts = line.split()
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
        if verb.lower() in ("/away", "/back"):
            reason = (argument.strip() or "Ausente") if verb.lower() == "/away" else ""
            if self.request_away(s, reason):
                self.entry.clear()
            return
        if text.startswith("/query "):
            self.query(text[7:].strip()); self.entry.clear(); return
        if text.startswith("/clear"):
            self.get_conv(s,name).rows.clear(); self.render(); self.entry.clear(); return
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
        if self.send(s,line):
            if text.lower().startswith("/ctcp "):
                self.open_conv(s, line.split()[1])
                self.add_row(s, line.split()[1], "•", "Consulta CTCP enviada.")
            sensitive,_=classify(line,s.profile.services.values())
            if dest and not sensitive:
                body=line.partition(" :")[2]
                if body.startswith("\x01ACTION "): body="* "+body[8:-1]
                self.add_row(s,dest,s.nick if s.is_channel(dest) else "Você",body,save=True, outgoing=True)
                self.open_conv(s,dest)
            self.entry.clear()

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
        if name!=STATUS:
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

    def chat_nick_clicked(self, url):
        s, name = self.active()
        nick = self.link_nick(url)
        if s and s.is_channel(name) and nick:
            self.send(s, f"WHOIS {nick}")

    def chat_menu(self, pos):
        nick = self.link_nick(QUrl(self.chat.anchorAt(pos)))
        screen_pos = self.chat.viewport().mapToGlobal(pos)
        if nick:
            self.show_nick_menu(nick, screen_pos)
        else:
            menu = self.chat.createStandardContextMenu(pos)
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
        if not s.ready:
            return menu
        menu.addAction("WHOIS", lambda: self.send(s, f"WHOIS {nick}"))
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
            for command in ("CHGHOST", "CHGIDENT", "CHGNAME", "SAJOIN", "SAPART", "TEMPSHUN", "KILL"):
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
                                f"Enviar o comando a seguir?\n{line}") != QMessageBox.StandardButton.Yes:
            return
        if s.token is not token or action not in available():
            self.statusBar().showMessage("O acesso ou a lista de usuários mudou. Abra o menu novamente.", 5000)
            return
        self.send(s, line, confirm=False)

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
    window.updates.start()
    sys.exit(app.exec())
