"""Shared IRC color and style input for messages, topics and aliases."""
import re
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QLineEdit, QMenu, QPushButton, QVBoxLayout,
)

from .formatting import PALETTE, TOKEN, active_codes, render


WEB_ADDRESS = re.compile(r"""(?<![\w@/.:])(?:https?://|www\.)[^\s<>"'“”‘’]+""", re.IGNORECASE)


def web_url(value):
    url = value if isinstance(value, QUrl) else QUrl(value, QUrl.ParsingMode.StrictMode)
    if (url.isValid() and url.scheme() in ("https", "http") and url.host()
            and "@" not in url.authority() and url.port() != 0):
        return url
    return None


def web_links(text):
    """Identify destinations before escaping HTML, including links with inline IRC styles."""
    visible = TOKEN.sub("", text)
    for match in WEB_ADDRESS.finditer(visible):
        label = match.group().rstrip(".,;:!?…")
        for left, right in (("(", ")"), ("[", "]"), ("{", "}")):
            extra = label.count(right) - label.count(left)
            while extra > 0 and label.endswith(right):
                label = label[:-1].rstrip(".,;:!?…")
                extra -= 1
        address = "https://" + label if label.lower().startswith("www.") else label
        url = web_url(address)
        if url:
            yield match.start(), match.start() + len(label), url.toString(QUrl.ComponentFormattingOption.FullyEncoded)


def conversation_links(text, prefixes):
    from urllib.parse import quote
    links = list(web_links(text))
    visible = TOKEN.sub("", text)
    if prefixes:
        pattern = r"(?<![^\s(])([" + re.escape(prefixes) + r"][^\s,;:<>]+)"
        for match in re.finditer(pattern, visible):
            channel = match.group().rstrip(".!?)]}")
            if len(channel) > 1 and not any(a < match.end() and match.start() < b for a, b, _ in links):
                links.append((match.start(), match.start() + len(channel), "channel:" + quote(channel, safe="")))
    return sorted(links)


def label_html(label, text, *, links=()):
    """Transparent labels inherit the visible background of their container."""
    container = label.parentWidget()
    container.ensurePolished()
    label.ensurePolished()
    return render(text, foreground=label.palette().color(label.foregroundRole()).name(),
                  background=container.palette().color(container.backgroundRole()).name(), links=links)


def color_menu(parent, insert):
    menu = QMenu(parent)
    for index, value in enumerate(PALETTE):
        if index == 0:
            group = menu
        elif index >= 16 and (index - 16) % 12 == 0:
            group = menu.addMenu(f"{index:02d} a {min(index+11, 98):02d}")
        swatch = QPixmap(16, 16)
        swatch.fill(QColor(value))
        group.addAction(QIcon(swatch), f"Cor {index:02d}", lambda checked=False, i=index: insert(i))
    menu.addAction("Padrão", lambda: insert(99))
    return menu


class IrcLineEdit(QLineEdit):
    KEYS = {Qt.Key.Key_K: "\x03", Qt.Key.Key_B: "\x02", Qt.Key.Key_I: "\x1d",
            Qt.Key.Key_U: "\x1f", Qt.Key.Key_O: "\x0f", Qt.Key.Key_R: "\x16"}

    def keyPressEvent(self, event):
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier and event.key() in self.KEYS:
            code = self.KEYS[event.key()]
            if code == "\x03" and self.hasSelectedText():
                menu = color_menu(self, self.insert_color)
                menu.aboutToHide.connect(menu.deleteLater)
                menu.popup(self.mapToGlobal(self.cursorRect().bottomLeft()))
            else:
                self.apply_style(code)
            event.accept()
            return
        super().keyPressEvent(event)

    def wrap(self, start, end):
        selected = self.selectedText()
        if selected:
            pos, length = self.selectionStart(), self.selectionLength()
            self.insert(start + selected + end)
            self.setSelection(pos + len(start), length)
        else:
            self.insert(start)
        self.setFocus()

    def apply_style(self, code):
        if code == "\x0f" and self.hasSelectedText():
            self.clear_formatting()
        else:
            self.wrap(code, code)

    def surrounding_text(self):
        # Qt counts positions in UTF-16 units, even for emoji.
        pos = self.selectionStart() if self.hasSelectedText() else self.cursorPosition()
        text = self.text().encode("utf-16-le")
        end = pos + self.selectionLength()
        return text[:2 * pos].decode("utf-16-le"), text[2 * end:].decode("utf-16-le")

    def clear_formatting(self):
        if not self.text():
            self.setFocus()
            return
        if not self.hasSelectedText():
            self.selectAll()
        before, after = self.surrounding_text()
        selected = self.selectedText()
        # Include the controls immediately around the selection. Restore any
        # formatting that should still apply to the following words.
        left = len(before)
        for match in reversed(list(TOKEN.finditer(before))):
            if match.end() != left:
                break
            left = match.start()
        right = 0
        while match := TOKEN.match(after, right):
            right = match.end()
        start = "\x0f" if active_codes(before[:left]) != ("", 99, 99) else ""
        end = ""
        if right < len(after):
            end, fg, bg = active_codes(before + selected + after[:right])
            if (fg, bg) != (99, 99):
                end += f"\x03{fg:02d},{bg:02d}"
        self.setSelection(self.selectionStart() - (len(before) - left),
                          self.selectionLength() + len(before) - left + right)
        self.insert(start + TOKEN.sub("", selected) + end)
        self.setFocus()

    def insert_color(self, index, *, background=False):
        before, after = self.surrounding_text()
        _, fg, bg = active_codes(before)
        color = f"\x03{fg:02d},{index:02d}" if background else f"\x03{index:02d}"
        if not background and (bg != 99 or (self.selectedText() or after).startswith(",")):
            color += f",{bg:02d}"
        # Edit an adjacent palette code in place when combining foreground and
        # background. Keep the selected words and their existing closing code.
        previous = TOKEN.findall(before)
        if (previous and previous[-1].startswith("\x03") and before.endswith(previous[-1])
                and (not self.hasSelectedText() or after.startswith("\x03"))):
            pos = len(before.encode("utf-16-le")) // 2 - len(previous[-1])
            length = self.selectionLength()
            self.setSelection(pos, len(previous[-1]))
            self.insert(color)
            if length:
                self.setSelection(pos + len(color), length)
            self.setFocus()
            return
        restore = "\x03" if (fg, bg) == (99, 99) and not after[:1].isdigit() else f"\x03{fg:02d},{bg:02d}"
        self.wrap(color, restore)

    def format_menu(self, parent):
        menu = QMenu("Formatar", parent)
        for label, background in (("Cor do texto", False), ("Cor de fundo", True)):
            colors = color_menu(menu, lambda index, bg=background: self.insert_color(index, background=bg))
            colors.setTitle(label)
            menu.addMenu(colors)
        menu.addSeparator()
        for label, code in (("Negrito\tCtrl+B", "\x02"), ("Itálico\tCtrl+I", "\x1d"),
                            ("Sublinhado\tCtrl+U", "\x1f"), ("Tachado", "\x1e"),
                            ("Monoespaçado", "\x11"), ("Inverter cores\tCtrl+R", "\x16")):
            action = menu.addAction(label, lambda checked=False, c=code: self.apply_style(c))
            font = action.font()
            font.setBold(code == "\x02")
            font.setItalic(code == "\x1d")
            font.setUnderline(code == "\x1f")
            font.setStrikeOut(code == "\x1e")
            action.setFont(font)
        menu.addSeparator()
        menu.addAction("Texto normal\tCtrl+O", lambda: self.apply_style("\x0f"))
        menu.addAction("Limpar formatação", self.clear_formatting)
        return menu

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        menu.addSeparator()
        menu.addMenu(self.format_menu(menu))
        menu.exec(event.globalPos())
        menu.deleteLater()


class TopicDialog(QDialog):
    def __init__(self, parent, channel, topic):
        super().__init__(parent)
        self.setWindowTitle(f"Alterar tópico · {channel}")
        self.resize(600, 210)
        layout = QVBoxLayout(self)
        self.input = IrcLineEdit(topic)
        layout.addWidget(self.input)
        color = QPushButton("Cor · Ctrl+K")
        color.setMenu(color_menu(color, self.input.insert_color))
        layout.addWidget(color)
        self.preview = QLabel()
        self.preview.setTextFormat(Qt.TextFormat.RichText)
        self.preview.setWordWrap(True)
        layout.addWidget(self.preview)
        self.input.textChanged.connect(self.update_preview)
        self.update_preview(topic)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

    def update_preview(self, value):
        self.preview.setText(label_html(self.preview, value) if value else "Canal sem tópico")
