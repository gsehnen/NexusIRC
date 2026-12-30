"""Network lists, session mentions, notification preferences and channel bans."""
from html import escape

from PySide6.QtCore import Qt, QSettings
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QVBoxLayout,
)

from .conversation import mask_preview
from . import config
from .channel import can_manage_bans
from .protocol import clean_text, pack

ROLE = Qt.ItemDataRole.UserRole
YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


def alerts_menu(parent):
    settings = QSettings(str(config.ROOT / "alerts.ini"), QSettings.Format.IniFormat, parent)
    menu = parent.settings.addMenu("Não perturbe")
    options = {}
    for key, label in (("quiet", "Ativar não perturbe"), ("mentions", "Permitir menções"),
                       ("private", "Permitir privados")):
        action = menu.addAction(label)
        action.setCheckable(True)
        action.setChecked(settings.value(key, False, type=bool))
        action.toggled.connect(lambda enabled, name=key: settings.setValue(name, enabled))
        options[key] = action
    return options


def alert_allowed(options, highlight, private):
    return (not options["quiet"].isChecked()
            or (highlight and options["mentions"].isChecked())
            or (private and options["private"].isChecked()))


def valid_word(value):
    return bool(value and not any(c.isspace() or ord(c) < 32 or c in ",\x7f" for c in value))


def channels(profile):
    return profile.channels.replace(",", " ").split()


def update_list(window, session, field, values, automatic=None):
    saved = window.saved_profile(session)
    for profile in (saved, session.profile):
        setattr(profile, field, values)
        if automatic is not None:
            profile.channels = ", ".join(automatic)
    window.persist()


class ListDialog(QDialog):
    def __init__(self, parent, title, hint):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(560, 420)
        layout = QVBoxLayout(self)
        info = QLabel(hint)
        info.setWordWrap(True)
        layout.addWidget(info)
        self.entry = QLineEdit()
        layout.addWidget(self.entry)
        self.items = QListWidget()
        self.items.setWordWrap(True)
        layout.addWidget(self.items)
        self.controls = QHBoxLayout()
        layout.addLayout(self.controls)

    def action(self, text, slot, enabled=True):
        button = QPushButton(text)
        button.setEnabled(enabled)
        button.setAutoDefault(False)
        button.clicked.connect(slot)
        self.controls.addWidget(button)
        return button


class NetworkList(ListDialog):
    def __init__(self, parent, session, favorites):
        title = "Favoritos" if favorites else "Ignorados"
        hint = ("Marque os canais que devem abrir ao conectar. Salve para aplicar as alterações."
                if favorites else "Mensagens, avisos pessoais e CTCP destes nicks serão ocultados nesta rede.")
        super().__init__(parent, f"{title} · {session.profile.name}", hint)
        self.session = session
        self.favorites = favorites
        self.field = "favorites" if favorites else "ignored"
        self.entry.setPlaceholderText("#canal" if favorites else "Nick exato")
        self.entry.returnPressed.connect(self.add)
        profile = parent.saved_profile(session)
        self.initial = channels(profile)
        self.original = list(getattr(profile, self.field))
        for value in self.original:
            self.append(value, any(session.key(ch) == session.key(value) for ch in self.initial))
        self.action("Adicionar", self.add)
        self.remove = self.action("Remover", self.remove_current, False)
        if favorites:
            self.join = self.action("Entrar", self.enter, False)
        self.items.currentRowChanged.connect(self.selection)
        self.controls.addStretch()
        self.action("Cancelar", self.reject)
        self.action("Salvar", self.save)

    def selection(self, index):
        self.remove.setEnabled(index >= 0)
        if self.favorites:
            self.join.setEnabled(index >= 0 and self.session.ready)

    def append(self, value, checked):
        item = QListWidgetItem(value, self.items)
        if self.favorites:
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def add(self):
        value = self.entry.text().strip()
        s = self.session
        valid = valid_word(value) and len(value.encode()) <= 180
        if self.favorites:
            valid = valid and s.is_channel(value) and len(value) > 1 and ":" not in value
        else:
            valid = (valid and not s.is_channel(value) and not s.is_service(value)
                     and s.key(value) != s.key(s.nick) and not any(c in ":!@*?" for c in value))
        if not valid:
            QMessageBox.warning(self, "Entrada inválida", "Confira o canal ou o nick informado.")
            return
        for i in range(self.items.count()):
            if s.key(self.items.item(i).text()) == s.key(value):
                self.items.setCurrentRow(i)
                return
        self.append(value, any(s.key(ch) == s.key(value) for ch in self.initial))
        self.items.setCurrentRow(self.items.count() - 1)
        self.entry.clear()

    def remove_current(self):
        self.items.takeItem(self.items.currentRow())

    def enter(self):
        item = self.items.currentItem()
        if item and self.session.ready and self.parent().send(self.session, "JOIN " + item.text()):
            self.save()

    def save(self):
        items = [self.items.item(i) for i in range(self.items.count())]
        values = [item.text() for item in items]
        automatic = None
        if self.favorites:
            key = self.session.key
            managed = {key(ch) for ch in self.original + values}
            automatic = [ch for ch in self.initial if key(ch) not in managed]
            automatic.extend(item.text() for item in items if item.checkState() == Qt.CheckState.Checked)
        update_list(self.parent(), self.session, self.field, values, automatic)
        self.accept()


class MentionsDialog(ListDialog):
    def __init__(self, parent):
        super().__init__(parent, "Menções · NexusIRC",
                         "Últimas 300 menções desta execução, em todas as redes. Clique duas vezes para ir à conversa aberta.")
        self.resize(760, 470)
        self.entry.setPlaceholderText("Pesquisar por rede, conversa, nick ou mensagem")
        self.entry.textChanged.connect(self.refresh)
        self.items.itemDoubleClicked.connect(self.jump)
        self.action("Limpar menções", self.clear)
        self.controls.addStretch()
        self.action("Atualizar", self.refresh)
        self.action("Fechar", self.accept)
        self.refresh()

    def refresh(self):
        self.items.clear()
        query = self.entry.text().strip().casefold()
        for pid, name, stamp, sender, text in reversed(self.parent().mentions):
            s = self.parent().sessions.get(pid)
            if not s:
                continue
            line = f"{stamp}   {s.profile.name} · {name}   {sender}   {clean_text(text)}"
            if query in line.casefold():
                item = QListWidgetItem(line, self.items)
                item.setData(ROLE, (pid, name))

    def jump(self, item):
        pid, name = item.data(ROLE)
        s = self.parent().sessions.get(pid)
        if s and s.key(name) in s.convs:
            self.parent().open_conv(s, name)
            self.accept()
        else:
            QMessageBox.information(self, "Menções", "Essa conversa já foi fechada.")

    def clear(self):
        self.parent().mentions.clear()
        self.refresh()




class BansDialog(ListDialog):
    def __init__(self, parent, session, conv):
        super().__init__(parent, f"Banimentos · {conv.name} · {session.profile.name}",
                         "Consulte a lista do servidor. Selecione uma máscara para remover o banimento.")
        self.session, self.conv, self.token = session, conv, session.token
        self.entry.setPlaceholderText("Máscara, por exemplo nick!*@*")
        self.state = QLabel()
        self.layout().insertWidget(3, self.state)
        self.action("Adicionar…", lambda: self.change(True))
        self.remove = self.action("Remover…", lambda: self.change(False), False)
        self.items.currentRowChanged.connect(lambda row: self.remove.setEnabled(row >= 0))
        self.controls.addStretch()
        self.action("Atualizar", self.reload)
        self.action("Fechar", self.accept)

    def allowed(self):
        s = self.session
        return (s.token is self.token and s.convs.get(s.key(self.conv.name)) is self.conv
                and can_manage_bans(s, self.conv))

    def reload(self):
        if not self.allowed():
            self.reject()
            return
        self.items.clear()
        self.state.setText("Consultando a rede…")
        self.parent().send(self.session, f"MODE {self.conv.name} +b", confirm=False)

    def receive(self, session, code, args):
        if (session is not self.session or not self.allowed() or len(args) < 2
                or session.key(args[1]) != session.key(self.conv.name)):
            return False
        if code == "367" and len(args) >= 3:
            mask = args[2]
            label = f"{mask}   ·   {args[3]}" if len(args) > 3 else mask
            item = QListWidgetItem(label, self.items)
            item.setData(ROLE, mask)
        elif code == "368":
            self.state.setText(f"{self.items.count()} banimento(s)")
        elif code in ("403", "442", "472", "478", "482"):
            self.state.setText("A rede recusou a operação. Confira suas permissões e a máscara.")
            return False
        else:
            return False
        return True

    def change(self, add):
        if not self.allowed():
            self.reject()
            return
        selected = self.items.currentItem()
        if not add and not selected:
            return
        mask = self.entry.text().strip() if add else selected.data(ROLE)
        line = f"MODE {self.conv.name} {'+b' if add else '-b'} {mask}"
        try:
            if not valid_word(mask) or mask.startswith(":"):
                raise ValueError("Informe uma única máscara válida.")
            pack(line)
        except ValueError as exc:
            QMessageBox.warning(self, "Banimentos", str(exc))
            return
        if QMessageBox.question(self, "Confirmar banimento",
                                f"Enviar <b>{escape(line)}</b> para a rede?<br>{escape(mask_preview(self.session, self.conv, mask)) if add else ''}", YES | NO, NO) != YES:
            return
        if self.allowed() and self.parent().send(self.session, line, confirm=False):
            self.entry.clear()
            self.reload()
