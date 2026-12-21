"""Network and conversation groups for the left-hand tree."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

from .icons import symbol

GENERAL = "Avisos gerais"
BOTS = "Avisos dos serviços"
CHANNELS = "Canais"
PRIVATE = "Privados"
GROUPS = {
    GENERAL: ("bell", "#ffc674", "#925100"),
    BOTS: ("bot", "#bcb1ff", "#6043ba"),
    CHANNELS: ("join", "#67d9ca", "#006e65"),
    PRIVATE: ("chat", "#87c4ff", "#195ba2"),
}
UNREAD_ROLE = Qt.ItemDataRole.UserRole + 1


class ConversationGroup(QTreeWidgetItem):
    def __init__(self, network, title, dark):
        super().__init__(network, [title])
        self.title = title
        self.setFlags(Qt.ItemFlag.ItemIsEnabled)
        font = self.font(0)
        font.setBold(True)
        font.setPixelSize(12)
        self.setFont(0, font)
        self.apply_theme(dark)
        self.setExpanded(True)

    def apply_theme(self, dark):
        name, on_dark, on_light = GROUPS[self.title]
        color = on_dark if dark else on_light
        self.setIcon(0, symbol(name, dark, color=color))
        self.setForeground(0, QColor(color))

    def refresh(self):
        count = 0
        if not self.isExpanded():
            count = sum(self.child(i).data(0, UNREAD_ROLE) or 0 for i in range(self.childCount()))
        self.setText(0, f"{self.title}  ({count})" if count else self.title)


class ConversationTree(QTreeWidget):
    def __init__(self):
        super().__init__()
        self.setHeaderHidden(True)
        self.setIndentation(16)
        self.itemCollapsed.connect(self.refresh_group)
        self.itemExpanded.connect(self.refresh_group)

    @staticmethod
    def refresh_group(item):
        if isinstance(item, ConversationGroup):
            item.refresh()

    def mousePressEvent(self, event):
        # Clicking a heading must leave the current chat and input target intact.
        item = self.itemAt(event.position().toPoint())
        if isinstance(item, ConversationGroup):
            if event.button() == Qt.MouseButton.LeftButton:
                item.setExpanded(not item.isExpanded())
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if not isinstance(self.itemAt(event.position().toPoint()), ConversationGroup):
            super().mouseDoubleClickEvent(event)
