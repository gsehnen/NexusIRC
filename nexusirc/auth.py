"""Profile-scoped credentials held by the desktop Secret Service."""
import json
from contextlib import closing

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)

from .protocol import atom, pack


class KeyringError(Exception):
    pass


def secret_id(profile, kind, user=None):
    if kind == "nick":
        account = [profile.nick, profile.services.get("ns", "NickServ")]
    elif kind == "pass":
        # The ZNC account and network are part of the secret itself.
        account = []
    else:
        account = [user if user is not None else profile.oper_user]
    return json.dumps([profile.id, profile.host.lower(), profile.port, kind, *account])


def secret(profile, kind, value=None, *, user=None):
    """Read, replace or clear one credential. No fallback to plaintext files."""
    key = secret_id(profile, kind, user)
    try:
        from keyring.backends.SecretService import Keyring
        backend = Keyring()
        if value is None:
            return backend.get_password("NexusIRC", key) or ""
        if value:
            backend.set_password("NexusIRC", key, value)
        elif backend.get_password("NexusIRC", key) is not None:
            backend.delete_password("NexusIRC", key)
    except Exception as exc:
        raise KeyringError("Não foi possível acessar o chaveiro do sistema. Desbloqueie o chaveiro e tente novamente.") from exc


def forget_profile(profile_id):
    """Also remove credentials scoped to previous hosts or nicks of this profile."""
    try:
        from keyring.backends.SecretService import Keyring
        backend = Keyring()
        collection = backend.get_preferred_collection()
        with closing(collection.connection):
            for item in collection.search_items({"service": "NexusIRC"}):
                try:
                    key = json.loads(item.get_attributes().get("username", ""))
                except ValueError:
                    continue
                if (isinstance(key, list) and len(key) >= 4 and key[0] == profile_id
                        and (key[3], len(key)) in (("pass", 4), ("oper", 5), ("nick", 6))):
                    item.delete()
    except Exception as exc:
        raise KeyringError("Não foi possível concluir a limpeza das senhas no chaveiro do sistema.") from exc


class OperSettings(QDialog):
    def __init__(self, parent, session):
        super().__init__(parent)
        self.setWindowTitle("Configurações de IRCop")
        self.setMinimumWidth(530)
        layout = QVBoxLayout(self)
        title = QLabel("IRCop por rede")
        title.setObjectName("heading")
        layout.addWidget(title)
        form = QFormLayout()
        layout.addLayout(form)
        self.network = QComboBox()
        for s in parent.sessions.values():
            profile = parent.saved_profile(s)
            self.network.addItem(f"{profile.name} · {profile.host}", profile.id)
        self.network.setCurrentIndex(self.network.findData(session.profile.id))
        form.addRow("Rede", self.network)
        self.user = QLineEdit()
        form.addRow("Usuário OPER", self.user)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Senha OPER", self.password)
        self.auto = QCheckBox("Autenticar ao conectar nesta rede")
        self.forget = QCheckBox("Apagar senha salva")
        self.forget.toggled.connect(self.password.setDisabled)
        self.forget.toggled.connect(self.refresh)
        form.addRow(self.auto)
        form.addRow(self.forget)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setObjectName("muted")
        layout.addWidget(self.hint)
        layout.addStretch()
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.tools = QPushButton("Ferramentas…")
        self.login = QPushButton("Autenticar agora")
        self.save = QPushButton("Salvar")
        self.save.setObjectName("primary")
        for btn in (self.tools, self.login, self.save):
            box.addButton(btn, QDialogButtonBox.ButtonRole.ActionRole)
        box.rejected.connect(self.reject)
        self.tools.clicked.connect(self.show_tools)
        self.login.clicked.connect(self.authenticate)
        self.save.clicked.connect(self.store)
        layout.addWidget(box)
        self.network.currentIndexChanged.connect(self.select)
        self.select()
        parent.bridge.status.connect(self.refresh)

    def select(self):
        self.session = self.parent().sessions[self.network.currentData()]
        self.profile = self.parent().saved_profile(self.session)
        self.user.setText(self.profile.oper_user)
        self.password.clear()
        self.password.setPlaceholderText("Deixe em branco para usar a senha salva")
        self.auto.setChecked(self.profile.auto_oper)
        self.forget.setChecked(False)
        self.refresh()

    def refresh(self, *_):
        live = self.session.profile
        matches = (live.host, live.port) == (self.profile.host, self.profile.port)
        connected = self.session.ready and matches
        self.tools.setEnabled(connected)
        self.login.setEnabled(connected and live.tls and not self.forget.isChecked())
        self.hint.setText("Salvar guarda a senha no chaveiro do sistema. Autenticar agora usa a senha uma vez. "
                          + ("O envio de OPER exige TLS." if not self.profile.tls else
                             "Conecte-se à rede selecionada para usar as ferramentas." if not connected else
                             "A rede confirma os privilégios de IRCop."))

    def store(self):
        p = self.profile
        try:
            username = self.user.text().strip()
            password = "" if self.forget.isChecked() else self.password.text()
            if username:
                atom(username)
            if password or self.auto.isChecked():
                if not username:
                    raise ValueError("Preencha o usuário OPER.")
                if not p.tls:
                    raise ValueError("Ative TLS no perfil para usar a senha de IRCop.")
            if self.auto.isChecked() and (self.forget.isChecked() or
                                         not (password or secret(p, "oper", user=username))):
                raise ValueError("Informe a senha ou desative a autenticação automática.")
            if self.forget.isChecked():
                secret(p, "oper", "")
            elif password:
                pack(f"OPER {username} {password}")
                secret(p, "oper", password, user=username)
        except (KeyringError, ValueError) as exc:
            QMessageBox.warning(self, "IRCop", str(exc))
            return
        p.oper_user, p.auto_oper = username, self.auto.isChecked()
        self.parent().persist()
        self.accept()

    def authenticate(self):
        if not self.session.ready or not self.session.profile.tls:
            return
        try:
            username = atom(self.user.text().strip())
            password = self.password.text() or secret(self.profile, "oper", user=username)
            if not password:
                raise ValueError("Informe a senha OPER.")
        except (KeyringError, ValueError) as exc:
            QMessageBox.warning(self, "IRCop", str(exc))
            return
        if self.parent().send(self.session, f"OPER {username} {password}"):
            self.parent().open_alerts(self.session)
            self.accept()

    def show_tools(self):
        if self.session.ready:
            self.accept()
            self.parent().oper_tools(self.session)
