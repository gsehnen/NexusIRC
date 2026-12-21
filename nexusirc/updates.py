"""Check the public release feed and download verified archives on request."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import time

from PySide6.QtCore import QSettings, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QPlainTextEdit,
    QPushButton, QVBoxLayout,
)

from . import __version__, config
from .version import version_key

API = "https://api.github.com/repos/gsehnen/NexusIRC/releases/latest"
RELEASES = "https://github.com/gsehnen/NexusIRC/releases"
MAX_METADATA = 512 * 1024
MAX_PACKAGE = 16 * 1024 * 1024
DAY = 86400


@dataclass(frozen=True)
class Release:
    version: str
    notes: str
    size: int
    digest: str

    @property
    def filename(self):
        return f"NexusIRC-{self.version}.tar.gz"

    @property
    def url(self):
        return f"{RELEASES}/download/v{self.version}/{self.filename}"

    def save(self, directory, content):
        if len(content) != self.size or hashlib.sha256(content).hexdigest() != self.digest:
            raise ValueError("A verificação SHA-256 ou de tamanho falhou. Pacote descartado.")
        path = Path(directory) / self.filename
        with path.open("xb") as output:
            try:
                output.write(content)
                output.flush()
            except OSError:
                path.unlink(missing_ok=True)
                raise
        return path


def parse_release(data, current=__version__):
    if len(data) > MAX_METADATA:
        raise ValueError("Resposta muito grande.")
    item = json.loads(data)
    if not isinstance(item, dict) or item.get("draft") is not False or item.get("prerelease") is not False:
        raise ValueError("Publicação inválida.")
    tag = item.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v"):
        raise ValueError("Tag inválida.")
    version = tag[1:]
    if version_key(version) <= version_key(current):
        return None
    notes = item.get("body")
    if not isinstance(notes, str) or not notes.strip() or item.get("immutable") is not True:
        raise ValueError("A versão precisa de notas e de proteção contra alterações.")
    if isinstance(item.get("assets"), list):
        for asset in item["assets"]:
            if not isinstance(asset, dict):
                continue
            digest, size = asset.get("digest"), asset.get("size")
            if (type(size) is int and 0 < size <= MAX_PACKAGE and isinstance(digest, str)
                    and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
                release = Release(version, notes.strip(), size, digest[7:])
                if asset.get("name") == release.filename and asset.get("browser_download_url") == release.url:
                    return release
    raise ValueError("Pacote oficial ou SHA-256 indisponível.")


def allowed_redirect(url):
    return (url.isValid() and url.scheme() == "https" and url.host() == "release-assets.githubusercontent.com"
            and not url.userInfo() and url.port(443) == 443)


class UpdatesDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Atualizações do NexusIRC")
        self.resize(560, 390)
        self.settings = QSettings(str(config.ROOT / "updates.ini"), QSettings.Format.IniFormat)
        self.network = QNetworkAccessManager(self)
        self.reply = self.release = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check_if_due)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        self.heading = QLabel(f"NexusIRC {__version__}")
        self.heading.setObjectName("heading")
        layout.addWidget(self.heading)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setPlaceholderText("As novidades da próxima versão vão aparecer aqui.")
        layout.addWidget(self.notes)
        self.automatic = QCheckBox("Procurar atualizações diariamente no GitHub")
        self.automatic.setChecked(self.settings.value("automatic", True, type=bool))
        self.automatic.toggled.connect(lambda enabled: self.settings.setValue("automatic", enabled))
        layout.addWidget(self.automatic)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        for label, callback in (("Ver versões", self.open_releases), ("Verificar agora", self.check),
                                ("Baixar atualização…", self.download), ("Fechar", self.close)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            buttons.addWidget(button)
            if callback == self.check:
                self.check_button = button
            if callback == self.download:
                self.download_button = button
                button.setObjectName("primary")
                button.hide()

    def open_releases(self):
        QDesktopServices.openUrl(QUrl(RELEASES))

    def start(self):
        self.timer.start(3600 * 1000)
        QTimer.singleShot(2500, self.check_if_due)

    def check_if_due(self):
        last = self.settings.value("last_check", 0, type=int)
        if self.automatic.isChecked() and not self.isVisible() and not 0 <= time.time() - last < DAY:
            self.check(background=True)

    def check(self, *, background=False):
        if not background:
            self.show()
            self.raise_()
        if self.reply is not None:
            if not background:
                self.background = False
            return
        self.background = background
        self.release = None
        self.heading.setText(f"NexusIRC {__version__}")
        self.notes.clear()
        self.download_button.hide()
        self.settings.setValue("last_check", int(time.time()))
        self.status.setText("Consultando a versão mais recente no GitHub…")
        self._get(QUrl(API), MAX_METADATA)

    def download(self):
        if self.reply is not None or not self.release:
            return
        directory = QFileDialog.getExistingDirectory(self, "Salvar pacote em")
        if directory:
            self.directory = directory
            self.status.setText("Baixando o pacote para verificar o SHA-256…")
            self._get(QUrl(self.release.url), self.release.size, redirect=True)

    def _get(self, url, limit, redirect=False):
        self.check_button.setEnabled(False)
        self.download_button.setEnabled(False)
        request = QNetworkRequest(url)
        request.setRawHeader(b"User-Agent", b"NexusIRC")
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setTransferTimeout(15000)
        reply = self.reply = self.network.get(request)
        reply.setReadBufferSize(limit + 1)
        reply.readyRead.connect(lambda: reply.abort() if reply.bytesAvailable() > limit else None)
        reply.finished.connect(lambda: self._finished(reply, redirect))

    def _finished(self, reply, redirect):
        self.reply = None
        reply.deleteLater()
        self.check_button.setEnabled(True)
        self.download_button.setEnabled(True)
        code = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        target = reply.attribute(QNetworkRequest.Attribute.RedirectionTargetAttribute)
        if redirect and code in (301, 302, 303, 307, 308) and target and allowed_redirect(target):
            self._get(target, self.release.size)
            return
        if code == 404 and not self.release:
            self.status.setText("Ainda não há versões publicadas.")
            return
        if code != 200 or reply.error() != QNetworkReply.NetworkError.NoError:
            self.status.setText("Não foi possível acessar a versão oficial. Tente de novo mais tarde.")
            return
        data = bytes(reply.readAll())
        if self.release:
            try:
                path = self.release.save(self.directory, data)
                self.status.setText(f"SHA-256 conferido. Extraia {path} em uma nova pasta, feche o "
                                    "NexusIRC e execute ./install.sh nela para atualizar os atalhos.")
            except FileExistsError:
                self.status.setText("O arquivo já existe. Escolha outra pasta.")
            except OSError:
                self.status.setText("Não foi possível salvar o arquivo. Confira a pasta e o espaço livre.")
            except ValueError as exc:
                self.status.setText(str(exc))
            return
        try:
            self.release = parse_release(data)
        except (ValueError, RecursionError):
            self.status.setText("Não foi possível validar a publicação. Confira as versões no GitHub.")
            return
        if not self.release:
            self.status.setText("Você já está usando a versão mais recente ou uma versão de desenvolvimento.")
            return
        self.heading.setText(f"NexusIRC {self.release.version} disponível")
        self.status.setText(f"Você usa a versão {__version__}. Confira as novidades antes de baixar.")
        self.notes.setPlainText(self.release.notes)
        self.download_button.show()
        if self.background and self.automatic.isChecked():
            self.show()
