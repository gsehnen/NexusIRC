"""Small scalable menu symbols and the unread counter."""
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt, QRectF, QSize
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

ICON = str(Path(__file__).with_name("nexusirc.svg"))
# Leave four pixels between the toolbar symbol and its button label.
TOOLBAR_ICON_SIZE = QSize(20, 16)
PATHS = {
    "star": "M12 2l3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1Z",
    "mute": "M4 4l16 16M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0Z",
    "update": "M4 10a8 8 0 0 1 14-4l2 2m0-5v5h-5M20 14a8 8 0 0 1-14 4l-2-2m0 5v-5h5",
    "trash": "M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7",
    "network": "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M2 12h20M12 2c-6 4-6 16 0 20 6-4 6-16 0-20",
    "bell": "M18 9a6 6 0 0 0-12 0c0 6-3 6-3 8h18c0-2-3-2-3-8M10 20a2.5 2.5 0 0 0 4 0M12 2v1",
    "bot": "M12 3v4M10 3h4M6 7h12a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2M8 11v2m8-2v2m-6 3h4M2 12v3m20-3v3",
    "format": "M2 20 8 4l6 16M5 14h6M22 11v9M22 15.5a3.5 4.5 0 1 1-7 0 3.5 4.5 0 1 1 7 0",
    "settings": "M3 6h4m4 0h10M3 12h10m4 0h4M3 18h4m4 0h10M7 4h4v4H7zM13 10h4v4h-4zM7 16h4v4H7z",
    "user": "M4 21v-2a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v2M16 7a4 4 0 1 1-8 0a4 4 0 1 1 8 0",
    "chat": "M5 3h14a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H9l-6 4V5a2 2 0 0 1 2-2M7 9h10M7 13h6",
    "edit": "M5 14 16 3l5 5-11 11-7 2zM13 6l5 5",
    "shield": "M12 2 3 6v5q0 7 9 11 9-4 9-11V6zM8 12l3 3 5-6",
    "code": "M7 6l-5 6 5 6M17 6l5 6-5 6M14 3l-4 18",
    "copy": "M8 8h13v13H8zM4 15H3V3h12v1",
    "search": "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6",
    "logs": "M5 3h14v18H5zM9 8h6M9 12h6M9 16h4",
    "join": "M4 8h17M3 16h17M10 3 6 21M18 3l-4 18",
    "new": "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M7 12h10M12 7v10",
    "power": "M12 2v10M7 5a9 9 0 1 0 10 0",
    "away": "M20 14a9 9 0 1 1-10-11 9 9 0 0 0 10 11z",
    "exit": "M10 4H4v16h6M9 12h12M16 7l5 5-5 5",
    "pulse": "M2 12h5l3-9 4 18 3-9h5",
    "plus": "M4 12h16M12 4v16",
    "minus": "M4 12h16",
}


@lru_cache(maxsize=64)
def symbol(name, dark, *, toolbar=False, color=None):
    if not color:
        color = "#ffffff" if name == "new" else ("#aebaff" if dark else "#4650b8")
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path d="{PATHS[name]}" stroke="{color}" stroke-width="2" fill="none" '
           'stroke-linejoin="round" stroke-linecap="round"/></svg>')
    image = QPixmap(TOOLBAR_ICON_SIZE * 2 if toolbar else QSize(40, 40))
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    QSvgRenderer(svg.encode()).render(painter, QRectF(0, 0, image.height(), image.height()))
    painter.end()
    return QIcon(image)


def menu_icons(menu, dark):
    labels = {
        "Ignorar": "mute", "Ignorados": "mute", "Deixar de ignorar": "user", "Não perturbe": "mute",
        "Menções": "bell", "Exportar": "copy", "Banimentos": "shield",
        "Favoritos": "star", "Adicionar aos favoritos": "star", "Remover dos favoritos": "star",
        "Editar perfil": "edit", "Aliases": "code", "Nomes dos serviços": "settings",
        "IRCop": "shield", "Tema": "away", "Conectar": "power", "Desconectar": "exit",
        "Alterar tópico": "edit", "Sair": "exit", "Fechar": "exit",
        "Copiar": "copy", "WHOIS": "search", "CTCP": "pulse", "IRCd": "settings",
        "Services": "shield", "Dar ": "plus", "Remover rede": "trash", "Remover ": "minus", "Kick": "exit",
        "Abrir PVT": "user", "Entrar em canal": "join", "Atualizações": "update",
    }
    for action in menu.actions():
        name = next((name for label, name in labels.items() if action.text().startswith(label)), None)
        if name and not action.isCheckable():
            action.setIcon(symbol(name, dark))
        if action.menu():
            menu_icons(action.menu(), dark)


def app_icon(count):
    base = QIcon(ICON)
    if not count:
        return base
    pixmap = base.pixmap(128, 128)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    circle = QRectF(64, 0, 64, 64)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#d21843"))
    painter.drawEllipse(circle)
    font = painter.font()
    font.setBold(True)
    font.setPixelSize(32 if count < 100 else 24)
    painter.setFont(font)
    painter.setPen(QColor("#ffffff"))
    painter.drawText(circle, Qt.AlignmentFlag.AlignCenter, str(count) if count < 100 else "99+")
    painter.end()
    return QIcon(pixmap)


def update_dock(count):
    """Ubuntu Dock/Unity launcher hint, in addition to Qt's window and tray icons."""
    from PySide6.QtWidgets import QApplication
    if QApplication.platformName() not in ("xcb", "wayland", "wayland-egl"):
        return
    try:
        from PySide6.QtDBus import QDBusConnection, QDBusMessage
    except ImportError:
        return
    bus = QDBusConnection.sessionBus()
    if bus.isConnected():
        signal = QDBusMessage.createSignal("/NexusIRC/Launcher", "com.canonical.Unity.LauncherEntry", "Update")
        signal.setArguments(["application://nexusirc.desktop", {"count": count, "count-visible": count > 0}])
        bus.send(signal)
