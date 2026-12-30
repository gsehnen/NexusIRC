"""Conversation tools and display formatting."""
import re
from datetime import datetime
from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QListWidget, QMessageBox, QVBoxLayout

MODE_LABELS = {"n": "Somente participantes podem falar", "t": "Tópico protegido",
               "i": "Entrada por convite", "m": "Canal moderado", "k": "Entrada com chave",
               "l": "Limite de usuários", "s": "Canal secreto", "p": "Canal privado",
               "Q": "Kicks desativados"}


def calendar_label(day):
    dt = datetime.strptime(day, "%d/%m/%Y")
    days = "Segunda-feira Terça-feira Quarta-feira Quinta-feira Sexta-feira Sábado Domingo".split()
    months = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()
    return f"{days[dt.weekday()]}, {dt.day} de {months[dt.month-1]} de {dt.year}"


def mask_preview(session, conv, mask):
    if mask.startswith(("~", "$")) or "!" not in mask or "@" not in mask:
        return "A interpretação desta máscara depende do servidor."
    matcher = re.compile(re.escape(session.key(mask)).replace(r"\*", ".*").replace(r"\?", "."))
    matches, unknown = [], 0
    for key, entry in conv.nicks.items():
        nick = session.ranks.split(entry)[1]
        host = conv.hosts.get(key)
        if host is None:
            unknown += 1
        elif matcher.fullmatch(session.key(nick + "!" + host)):
            matches.append(nick)
    return f"Correspondências conhecidas ({len(matches)}): " + (", ".join(sorted(matches)) or "nenhuma") + f"\nSem ident/host: {unknown}"


def searchable(parent, title, lines):
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(650, 390)
    layout = QVBoxLayout(dialog)
    field = QLineEdit()
    field.setPlaceholderText("Pesquisar por nick, data ou ação")
    items = QListWidget()
    layout.addWidget(field)
    layout.addWidget(items)
    def refresh(text):
        items.clear()
        items.addItems([line for line in lines if text.casefold() in line.casefold()])
    field.textChanged.connect(refresh)
    refresh("")
    dialog.exec()


def confirm_link(parent, host, destination):
    box = QMessageBox(parent)
    box.setWindowTitle("Link externo")
    box.setTextFormat(Qt.TextFormat.RichText)
    box.setText(f"Abrir o domínio <b>{escape(host)}</b> no navegador?")
    box.setInformativeText(escape(destination))
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    copy = box.addButton("Copiar endereço", QMessageBox.ButtonRole.ActionRole)
    box.exec()
    if box.clickedButton() is copy:
        QApplication.clipboard().setText(destination)
    return box.clickedButton() is box.button(QMessageBox.StandardButton.Yes)
