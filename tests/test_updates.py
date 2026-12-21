"""Exercise the desktop update flow without an internet connection."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QUrl
from PySide6.QtNetwork import QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QApplication

from nexusirc.app import MainWindow
from nexusirc.updates import (
    API, DAY, MAX_METADATA, MAX_PACKAGE, RELEASES, allowed_redirect, parse_release,
)

PACKAGE = b"nexusirc-test"
FILENAME = "NexusIRC-999.10.0.tar.gz"
CDN = "https://release-assets.githubusercontent.com/example?test=1"


def metadata():
    return {
        "tag_name": "v999.10.0", "prerelease": False, "draft": False, "immutable": True,
        "body": "- Cores nos canais\n- <b>texto literal</b>",
        "assets": [{
            "name": FILENAME, "size": len(PACKAGE),
            "digest": "sha256:" + hashlib.sha256(PACKAGE).hexdigest(),
            "browser_download_url": f"{RELEASES}/download/v999.10.0/{FILENAME}",
        }],
    }


class ReleaseValidationTests(unittest.TestCase):
    def test_compare_numeric_versions(self):
        data = json.dumps(metadata())
        self.assertEqual(parse_release(data, "999.9.0").version, "999.10.0")
        self.assertIsNone(parse_release(data, "999.10.0"))
        self.assertIsNone(parse_release(data, "999.10.1"))

    def test_reject_malformed_unpublished_or_mutable_release(self):
        for data in (b"[]", b"null", b"{}", b"invalid", b" " * (MAX_METADATA + 1)):
            with self.assertRaises(ValueError):
                parse_release(data)
        for key, value in (("draft", True), ("prerelease", True), ("immutable", False),
                           ("body", ""), ("tag_name", "999.10.0"), ("tag_name", "v1.0.0/evil"),
                           ("assets", None), ("assets", [None]), ("assets", [])):
            with self.subTest(field=key), self.assertRaises(ValueError):
                parse_release(json.dumps({**metadata(), key: value}))

    def test_require_official_package_with_valid_size_and_digest(self):
        for key, value in (("name", "../app"), ("size", True), ("size", 0), ("size", MAX_PACKAGE + 1),
                           ("digest", ""), ("digest", "sha256:" + "x" * 64),
                           ("browser_download_url", "https://example.org/" + FILENAME)):
            item = metadata()
            item["assets"][0][key] = value
            with self.subTest(field=key), self.assertRaises(ValueError):
                parse_release(json.dumps(item))

    def test_redirect_only_to_github_assets_over_https(self):
        self.assertTrue(allowed_redirect(QUrl(CDN)))
        for wrong in ("http://release-assets.githubusercontent.com/file", "file:///tmp/app",
                      "https://release-assets.githubusercontent.com.example.org",
                      "https://user@release-assets.githubusercontent.com",
                      "https://release-assets.githubusercontent.com:8888"):
            self.assertFalse(allowed_redirect(QUrl(wrong)))

    def test_invalid_download_never_written_and_existing_files_preserved(self):
        release = parse_release(json.dumps(metadata()))
        with tempfile.TemporaryDirectory() as folder:
            for invalid in (b"short", b"x" * len(PACKAGE)):
                with self.assertRaises(ValueError):
                    release.save(folder, invalid)
            self.assertFalse(list(Path(folder).iterdir()))
            path = release.save(folder, PACKAGE)
            self.assertEqual(path.read_bytes(), PACKAGE)
            path.write_bytes(b"original")
            with self.assertRaises(FileExistsError):
                release.save(folder, PACKAGE)
            self.assertEqual(path.read_bytes(), b"original")


class UpdatesUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        root = patch("nexusirc.config.ROOT", self.folder)
        root.start()
        self.addCleanup(root.stop)
        self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.ui = self.window.updates
        self.ui.network = Mock()
        self.ui.network.get.side_effect = lambda request: Mock()

    def finish(self, code=200, content=None, target=None, error=QNetworkReply.NetworkError.NoError):
        reply = self.ui.reply
        reply.attribute.side_effect = {
            QNetworkRequest.Attribute.HttpStatusCodeAttribute: code,
            QNetworkRequest.Attribute.RedirectionTargetAttribute: QUrl(target) if target else None,
        }.get
        reply.error.return_value = error
        reply.readAll.return_value = json.dumps(metadata()).encode() if content is None else content
        reply.finished.connect.call_args.args[0]()
        reply.deleteLater.assert_called_once()

    def test_menu_action_and_repeated_clicks(self):
        self.assertFalse(self.ui.timer.isActive())
        menu = self.window.settings
        menu.aboutToShow.emit()
        action = next(a for a in menu.actions() if a.text().startswith("Atualizações"))
        self.assertFalse(action.icon().isNull())
        action.trigger()
        action.trigger()
        self.ui.network.get.assert_called_once()
        request = self.ui.network.get.call_args.args[0]
        self.assertEqual(request.url().toString(), API)
        self.assertEqual(request.attribute(QNetworkRequest.Attribute.RedirectPolicyAttribute),
                         QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        self.finish()
        self.assertEqual(self.ui.notes.toPlainText(), metadata()["body"])
        self.assertIn("999.10.0", self.ui.heading.text())
        self.assertTrue(self.ui.download_button.isVisible())

    def test_automatic_opt_out_throttling_and_silent_errors(self):
        self.ui.automatic.setChecked(False)
        self.ui.check_if_due()
        self.ui.network.get.assert_not_called()
        self.ui.automatic.setChecked(True)
        with patch("nexusirc.updates.time.time", return_value=2 * DAY) as now:
            self.ui.check_if_due()
            self.finish(404)
            self.assertFalse(self.ui.isVisible())
            self.ui.check_if_due()
            self.ui.network.get.assert_called_once()
            now.return_value += DAY
            self.ui.check_if_due()
            self.finish()
            self.assertTrue(self.ui.isVisible())
            self.assertTrue(self.ui.download_button.isEnabled())

    def test_offline_malformed_and_current_do_not_offer_download(self):
        for status, body in ((403, b""), (200, b"{}"), (200, b"not json"),
                             (200, json.dumps({**metadata(), "tag_name": "v0.0.0"}).encode())):
            self.ui.check()
            self.finish(status, body)
            self.assertTrue(self.ui.status.text())
            self.assertTrue(self.ui.download_button.isHidden())
            self.assertTrue(self.ui.check_button.isEnabled())

    def test_oversized_transfer_and_unexpected_redirect(self):
        self.ui.check()
        reply = self.ui.reply
        reply.bytesAvailable.return_value = MAX_METADATA + 1
        reply.readyRead.connect.call_args.args[0]()
        reply.abort.assert_called_once()
        self.finish(302, target=CDN)
        self.ui.network.get.assert_called_once()
        self.assertIsNone(self.ui.release)

    def test_verified_download_with_single_redirect(self):
        self.ui.check()
        self.finish()
        with patch("nexusirc.updates.QFileDialog.getExistingDirectory", return_value=str(self.folder)):
            self.ui.download_button.click()
            self.finish(302, target="https://example.org")
            self.assertIsNone(self.ui.reply)
            self.ui.download_button.click()
            self.finish(302, target=CDN)
            self.assertEqual(self.ui.network.get.call_args.args[0].url().toString(), CDN)
            self.finish(200, PACKAGE)
        self.assertEqual((self.folder / FILENAME).read_bytes(), PACKAGE)
        self.assertIn("SHA-256 conferido", self.ui.status.text())
        self.assertIn("./install.sh", self.ui.status.text())
