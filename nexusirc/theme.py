# Mode -> label and colors on dark/light backgrounds. PREFIX symbols vary by network.
NICK_STYLES = {
    "q": ("Fundador", "#f4a6d8", "#a3196d"),
    "a": ("Administrador", "#ffad83", "#ab410d"),
    "o": ("Operador", "#b8acff", "#5d37b1"),
    "h": ("Meio-operador", "#ffda78", "#835600"),
    "v": ("Voice", "#59d7bc", "#086d57"),
    "":  ("Usuário", "#a9c9ed", "#315a85"),
}

def nick_style(mode, dark):
    label, on_dark, on_light = NICK_STYLES.get(mode, NICK_STYLES[""])
    return label, on_dark if dark else on_light

MENU_LAYOUT = """
QPushButton[toolbar="true"] { padding: 4px 7px; font-size: 12px; }
QMenu { padding: 4px; }
QMenu::icon { left: 8px; }
QMenu::item { padding: 7px 18px 7px 14px; border-radius: 4px; }
QTreeWidget { padding: 0 4px; show-decoration-selected: 0; }
"""

DARK = """
QWidget { background: #131824; color: #e2e8f0; font-family: 'Inter','Noto Sans','Sans Serif'; font-size: 13px; }
QMainWindow, QDialog { background: #101520; }
QTreeView#channelDirectory { background-color: #141b28; alternate-background-color: #1b2535; color: #dce5f2; selection-background-color: #344c65; selection-color: #ffffff; border: 1px solid #202e41; }
QTreeView#channelDirectory::item { padding: 4px; }
QTreeView#channelDirectory::item:selected { background: #344c65; color: #ffffff; }
QHeaderView#directoryHeader::section { background: #202e41; color: #dce5f2; border: none; padding: 5px; }
QToolTip { background: #202e41; color: #dce5f2; border: 1px solid #344c65; padding: 4px; }
QLabel { background: transparent; }
QLabel#brand { font-size: 17px; font-weight: 800; color: #b3baff; }
QFrame#replyBox { border-left: 3px solid #539e93; border-radius: 4px; }
QLabel#heading { font-size: 20px; font-weight: 700; }
QLabel#muted { color: #8c9aaf; }
QFrame#rail, QFrame#right { background: #181f2d; border: 1px solid #242d3e; border-radius: 12px; }
QFrame#header { background: #181f2d; border: 1px solid #242d3e; border-radius: 12px; }
QPushButton, QToolButton { background: #242d40; border: 1px solid #35415a; border-radius: 7px; padding: 7px 11px; }
QPushButton:hover, QToolButton:hover { background: #354263; border-color: #787fdb; }
QPushButton:disabled { color: #687386; background: #1b2230; }
QPushButton#primary { background: #535bd1; border-color: #747cf0; color: white; font-weight: 600; }
QPushButton#primary:hover { background: #6c73e0; }
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit { background: #0f1420; border: 1px solid #303c51; border-radius: 7px; padding: 8px; selection-background-color: #535bd1; }
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus { border-color: #818cf8; }
QTreeWidget, QListWidget { background: transparent; border: none; outline: none; }
QTreeWidget::item, QListWidget::item { padding: 7px 5px; border-radius: 5px; }
QTreeWidget::item:selected, QListWidget::item:selected { background: #343c61; color: #e0e4ff; }
QTreeWidget::item:hover, QListWidget::item:hover { background: #252e40; }
QTextBrowser { background: #101520; border: 1px solid #293347; border-radius: 10px; padding: 12px; selection-background-color: #535bd1; }
QMenu { background: #202838; border: 1px solid #3b4760; }
QMenu::item:selected { background: #424d80; }
QStatusBar { color: #a7b2c6; }
QScrollBar:vertical { background: #151c29; width: 10px; }
QScrollBar::handle:vertical { background: #3b4863; min-height: 24px; border-radius: 4px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QTabWidget::pane { border: 1px solid #303b50; border-radius: 8px; }
QTabBar::tab { background: #1c2536; padding: 8px 14px; }
QTabBar::tab:selected { background: #343c61; color: #e0e4ff; }
""" + MENU_LAYOUT

LIGHT = """
QWidget { background: #f4f6fa; color: #202a3b; font-family: 'Inter','Noto Sans','Sans Serif'; font-size: 13px; }
QTreeView#channelDirectory { background-color: #ffffff; alternate-background-color: #edf2f8; color: #24364a; selection-background-color: #cbdef0; selection-color: #152f48; border: 1px solid #dce6ef; }
QTreeView#channelDirectory::item { padding: 4px; }
QTreeView#channelDirectory::item:selected { background: #cbdef0; color: #152f48; }
QHeaderView#directoryHeader::section { background: #dce6ef; color: #24364a; border: none; padding: 5px; }
QToolTip { background: #dce6ef; color: #24364a; border: 1px solid #cbdef0; padding: 4px; }
QLabel { background: transparent; }
QLabel#brand { color: #4650b8; font-size: 17px; font-weight: 800; }
QFrame#replyBox { border-left: 3px solid #539e93; border-radius: 4px; }
QLabel#heading { font-size: 20px; font-weight: 700; }
QLabel#muted { color: #59697e; }
QFrame#rail, QFrame#right, QFrame#header { background: #e8edf5; border: 1px solid #cfd8e6; border-radius: 12px; }
QPushButton { background: #e2e7f2; border: 1px solid #cbd4e4; border-radius: 7px; padding: 7px 11px; }
QPushButton:hover { background: #d3dcf0; }
QPushButton#primary { background: #535bd1; color:white; font-weight:600; }
QPushButton:disabled { color:#919aaa; }
QLineEdit, QComboBox, QSpinBox { background: #ffffff; border: 1px solid #ccd5e4; border-radius: 7px; padding: 8px; }
QTreeWidget, QListWidget { background: transparent; border: none; outline:none; }
QTreeWidget::item, QListWidget::item { padding: 7px 5px; border-radius: 5px; }
QTreeWidget::item:selected, QListWidget::item:selected { background:#ccd4f5; color:#202a3b; }
QTextBrowser { background: white; border: 1px solid #cfd8e6; border-radius: 10px; padding:12px; }
QMenu { background: white; border: 1px solid #cbd4e4; }
QMenu::item:selected { background:#ccd4f5; }
""" + MENU_LAYOUT
