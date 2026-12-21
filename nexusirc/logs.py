"""Browse current-session messages and opt-in SQLite history."""
import sqlite3
from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)
from .protocol import clean_text
from .formatting import TOKEN
from .icons import symbol
from .richtext import label_html


class LogsDialog(QDialog):
    PAGE = 100

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Logs · NexusIRC")
        self.resize(960, 580)
        self.history = parent.history
        layout = QVBoxLayout(self)
        title = QLabel("Logs de conversas")
        title.setObjectName("heading")
        heading = QHBoxLayout()
        heading.addWidget(title, 1)
        self.size_label = QLabel()
        self.size_label.setObjectName("muted")
        heading.addWidget(self.size_label)
        layout.addLayout(heading)
        filters = QHBoxLayout()
        self.network = QComboBox()
        for session in parent.sessions.values():
            self.network.addItem(session.profile.name, session.profile.id)
        try:
            for pid, name in self.history.archives().items():
                if pid not in parent.sessions:
                    self.network.addItem(f"{name} · removida", pid)
        except (OSError, sqlite3.Error):
            QMessageBox.warning(self, "Logs", "Não foi possível consultar os logs das redes removidas.")
        self.network.setCurrentIndex(max(0, self.network.findData(parent.current[0])))
        self.target = QComboBox()
        self.query = QLineEdit()
        self.query.setPlaceholderText("Buscar nick ou texto da mensagem")
        self.query.setClearButtonEnabled(True)
        self.search = QPushButton("Pesquisar")
        self.search.setObjectName("primary")
        for widget in (self.network, self.target, self.query, self.search):
            filters.addWidget(widget)
        filters.setStretch(2, 1)
        layout.addLayout(filters)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Data e hora", "Conversa", "Nick", "Mensagem"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        for col, width in enumerate((155, 145, 130)):
            self.table.setColumnWidth(col, width)
        layout.addWidget(self.table)
        # The viewport inherits its theme from the table before the first search.
        self.table.ensurePolished()
        footer = QHBoxLayout()
        self.clear_btn = QPushButton(symbol("trash", parent.dark), "Limpar logs…")
        self.clear_btn.setAutoDefault(False)
        self.clear_btn.setToolTip("Apagar os registros da rede e dos filtros selecionados, em todas as páginas")
        self.clear_btn.clicked.connect(self.clear_logs)
        footer.addWidget(self.clear_btn)
        self.info = QLabel()
        self.info.setObjectName("muted")
        footer.addWidget(self.info, 1)
        self.prev = QPushButton("Anteriores")
        self.next = QPushButton("Próximas")
        self.prev.clicked.connect(lambda: self.load(self.page - 1))
        self.next.clicked.connect(lambda: self.load(self.page + 1))
        for btn in (self.prev, self.next):
            btn.setAutoDefault(False)
            footer.addWidget(btn)
        layout.addLayout(footer)
        self.network.currentIndexChanged.connect(self.change_network)
        self.target.currentIndexChanged.connect(self.reset)
        self.search.clicked.connect(self.reset)
        self.query.returnPressed.connect(self.reset)
        self.change_network()

    def change_network(self):
        pid = self.network.currentData()
        self.session = self.parent().sessions.get(pid)
        self.target.blockSignals(True)
        self.target.clear()
        self.target.addItem("Todas as conversas", "")
        try:
            targets = set(self.history.targets(pid))
        except (OSError, sqlite3.Error):
            targets = set()
        if self.session:
            targets.update(row[1] for row in self.session.logs)
        for name in sorted(targets):
            if not self.session or self.parent().history_allowed(self.session, name):
                conv = self.session.convs.get(name) if self.session else None
                self.target.addItem(conv.name if conv else name, name)
        self.target.blockSignals(False)
        self.reset()

    def reset(self):
        self.term = self.query.text().strip().casefold()
        self.load(0)

    def live_rows(self, target):
        if not self.session:
            return []
        return [row for row in reversed(self.session.logs)
                if (not target or target == row[1])
                and self.term in clean_text(row[2] + " " + row[3]).casefold()]

    def clear_logs(self):
        if self.term != self.query.text().strip().casefold():
            self.reset()
        pid, target = self.network.currentData(), self.target.currentData()
        if not pid:
            return
        live = self.live_rows(target)
        try:
            count, last_id = self.history.deletion_scope(pid, target, self.term)
        except (OSError, sqlite3.Error):
            QMessageBox.warning(self, "Logs", "Não foi possível verificar os registros. Nada foi apagado.")
            return
        if not count and not live:
            self.reset()
            return
        scope = f"{escape(self.network.currentText())} · {escape(self.target.currentText())}"
        if self.term:
            scope += f"<br>Pesquisa por “{escape(self.query.text().strip())}”"
        prompt = (f"Apagar <b>{count + len(live)}</b> registro(s) de <b>{scope}</b>?<br><br>"
                  "Isso inclui todas as páginas do filtro e não pode ser desfeito. "
                  "As conversas abertas continuarão na tela.")
        if QMessageBox.question(self, "Limpar logs", prompt, QMessageBox.StandardButton.Yes |
                                QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        try:
            deleted = self.history.clear(pid, target, self.term, last_id)
        except (OSError, sqlite3.Error):
            QMessageBox.warning(self, "Logs", "Falha ao apagar os logs. Tente novamente.")
            return
        if live:
            # Preserve messages received during confirmation, even identical ones.
            selected = {id(row) for row in live}
            kept = [row for row in self.session.logs if id(row) not in selected]
            deleted += len(self.session.logs) - len(kept)
            self.session.logs.clear()
            self.session.logs.extend(kept)
        if count:
            try:
                self.setCursor(Qt.CursorShape.WaitCursor)
                self.history.compact()
            except sqlite3.Error:
                QMessageBox.warning(self, "Logs", "Os registros foram apagados, mas não foi possível compactar o arquivo.")
            finally:
                self.unsetCursor()
        self.change_network()
        if not self.session and self.target.count() == 1:
            self.network.removeItem(self.network.currentIndex())
        if target and self.target.findData(target) >= 0:
            self.target.setCurrentIndex(self.target.findData(target))
        self.info.setText("1 registro apagado" if deleted == 1 else f"{deleted} registros apagados")

    def load(self, page):
        self.page = max(0, page)
        target = self.target.currentData()
        start = self.page * self.PAGE
        session = self.session
        live = self.live_rows(target)
        rows = live[start:start+self.PAGE+1]
        try:
            if len(rows) <= self.PAGE:
                rows.extend(self.history.search(self.network.currentData(), target, self.term,
                                                self.PAGE+1-len(rows), max(0, start-len(live))))
            if not session:
                status = "Histórico de rede removida"
            else:
                status = "Histórico local ativado" if session.profile.history else "Gravação desativada · sessão e arquivos existentes"
        except (OSError, sqlite3.Error):
            status = "Não foi possível consultar o histórico local."
        self.table.setRowCount(0)
        self.clear_btn.setEnabled(bool(rows))
        size = self.history.file_size()
        amount = f"{size / 1048576:.1f} MB" if size >= 1048576 else f"{size / 1024:.0f} KB"
        self.size_label.setText(f"Arquivo de todas as redes · {amount}")
        self.prev.setEnabled(start > 0)
        self.next.setEnabled(len(rows) > self.PAGE)
        for stamp, key, sender, body in rows[:self.PAGE]:
            conv = session.convs.get(key) if session else None
            index = self.table.rowCount()
            self.table.insertRow(index)
            for col, value in enumerate((stamp, conv.name if conv else key, sender, clean_text(body))):
                self.table.setItem(index, col, QTableWidgetItem(value))
            if TOKEN.search(body):
                label = QLabel()
                label.setTextFormat(Qt.TextFormat.RichText)
                label.setWordWrap(True)
                label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                label.setMargin(3)
                self.table.item(index, 3).setForeground(Qt.GlobalColor.transparent)
                self.table.setCellWidget(index, 3, label)
                label.setText(label_html(label, body))
        self.table.scrollToTop()
        result = f"Página {self.page + 1}" if rows else "Nenhuma mensagem encontrada"
        self.info.setText(f"{result}  ·  {status}")
