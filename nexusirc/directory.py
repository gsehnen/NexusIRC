"""Browse the channels returned by one network's LIST command."""
from PySide6.QtCore import Qt, QSortFilterProxyModel, QTimer
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHeaderView, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QTreeView, QVBoxLayout)

from .protocol import clean_text
from .tools import valid_word


class ChannelDirectory(QDialog):
    def __init__(self, window, session):
        super().__init__(window)
        self.session = session
        self.setWindowTitle(f"Explorar canais · {session.profile.name}")
        self.resize(760, 460)
        layout = QVBoxLayout(self)
        heading = QLabel("Explorar canais")
        heading.setObjectName("heading")
        layout.addWidget(heading)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Pesquisar canal ou tópico")
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        self.model = QStandardItemModel(self)
        self.model.setHorizontalHeaderLabels(["Canal", "Pessoas", "Tópico"])
        self.filter = QSortFilterProxyModel(self)
        self.filter.setSourceModel(self.model)
        self.filter.setFilterKeyColumn(-1)
        self.filter.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.search.textChanged.connect(self.filter.setFilterFixedString)
        self.table = QTreeView()
        self.table.setObjectName("channelDirectory")
        self.table.header().setObjectName("directoryHeader")
        self.table.setModel(self.filter)
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(1, Qt.SortOrder.DescendingOrder)
        self.table.setColumnWidth(0, 200)
        self.table.setColumnWidth(1, 90)
        self.table.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)
        footer = QHBoxLayout()
        layout.addLayout(footer)
        self.status = QLabel()
        self.status.setObjectName("muted")
        footer.addWidget(self.status, 1)
        self.join = QPushButton("Entrar no canal")
        footer.addWidget(self.join)
        self.join.setEnabled(False)
        self.join.clicked.connect(lambda: self.enter(self.table.currentIndex()))
        self.table.selectionModel().currentChanged.connect(lambda index, _: self.join.setEnabled(index.isValid()))
        self.table.doubleClicked.connect(self.enter)
        self.rows = {}
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self.finish("A rede demorou a responder."))
        self.pending = False

    def begin(self):
        self.model.removeRows(0, self.model.rowCount())
        self.rows.clear()
        self.pending = True
        self.status.setText("Consultando a rede…")
        self.timer.start(60000)
        self.show()
        self.raise_()
        self.search.setFocus()

    def finish(self, message=""):
        self.pending = False
        self.timer.stop()
        self.status.setText(message or f"{len(self.rows)} canais recebidos · Duplo clique para entrar")

    def add(self, params):
        if len(params) < 4:
            return
        name, count, raw_topic = params[1:4]
        if not self.session.is_channel(name) or not valid_word(name) or ":" in name or len(name) < 2:
            return
        topic = clean_text(raw_topic) or "Sem tópico"
        key = self.session.key(name)
        if key not in self.rows:
            self.rows[key] = [QStandardItem(name), QStandardItem(), QStandardItem()]
            self.model.appendRow(self.rows[key])
        _, members, description = self.rows[key]
        members.setData(int(count) if count.isascii() and count.isdigit() and len(count) <= 9 else None,
                        Qt.ItemDataRole.DisplayRole)
        description.setText(topic)
        description.setToolTip(topic)
        self.timer.start(60000)

    def enter(self, index):
        if not index.isValid() or not self.session.ready:
            return
        name = index.siblingAtColumn(0).data()
        window = self.parent()
        conv = self.session.convs.get(self.session.key(name))
        if conv and conv.joined:
            window.open_conv(self.session, conv.name)
        elif not window.send(self.session, "JOIN " + name):
            return
        self.hide()
