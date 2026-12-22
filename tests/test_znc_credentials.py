"""Exercise the profile editor and login flow with an isolated desktop keyring."""
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QLineEdit, QMessageBox

from nexusirc.app import CredentialsDialog, MainWindow, ProfileDialog
from nexusirc.auth import secret_id
from nexusirc.config import Profile, export_profiles, load_profiles, save_profiles


class ZncCredentialsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for key in ("ROOT", "DATA"):
            self.mock(patch("nexusirc.config." + key, self.folder))
        self.vault = {}
        self.backend = self.mock(patch("keyring.backends.SecretService.Keyring")).return_value
        self.backend.set_password.side_effect = lambda service, key, value: self.vault.update({key: value})
        self.backend.get_password.side_effect = lambda service, key: self.vault.get(key)
        self.backend.delete_password.side_effect = lambda service, key: self.vault.pop(key)
        self.warn = self.mock(patch.object(QMessageBox, "warning"))
        self.conn = self.mock(patch("nexusirc.app.IRCConnection"))
        self.conn.return_value.thread = None
        self.p = Profile(host="znc.example.org", port=5007, ask_pass=True)
        self.password = "conta/rede: Senha:com espaços "
        save_profiles([self.p])
        self.w = MainWindow()
        self.addCleanup(self.w.close)

    def mock(self, obj):
        result = obj.start()
        self.addCleanup(obj.stop)
        return result

    def test_old_profile_can_remember_at_login_and_restart_without_prompt(self):
        path = self.folder / "profiles.json"
        old = json.loads(path.read_text())
        del old[0]["saved_pass"]
        path.write_text(json.dumps(old))
        self.assertFalse(load_profiles()[0].saved_pass)
        p = self.w.profiles[0]
        p.auto_connect = True
        dialog = CredentialsDialog(self.w, p, True)
        self.assertFalse(dialog.remember_pass.isChecked())
        dialog.password.setText(self.password)
        dialog.remember_pass.setChecked(True)
        with patch("nexusirc.app.CredentialsDialog", return_value=dialog), \
                patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.w.connect_current()
        self.assertEqual(self.conn.call_args.args[1], self.password)
        self.assertTrue(load_profiles()[0].saved_pass)
        self.assertFalse(load_profiles()[0].ask_pass)
        self.assertNotIn("conta/rede", path.read_text())
        self.assertEqual(self.vault, {secret_id(p, "pass"): self.password})
        self.assertNotIn("conta", secret_id(p, "pass"))
        restarted = MainWindow()
        self.addCleanup(restarted.close)
        with patch("nexusirc.app.CredentialsDialog") as prompt:
            restarted.setup_first_run()
            restarted.connect_current()
            prompt.assert_not_called()
        self.assertEqual([c.args[1] for c in self.conn.call_args_list], [self.password] * 3)
        self.warn.assert_not_called()

    def test_profile_save_keep_replace_forget_and_export(self):
        dialog = ProfileDialog(self.w, self.p)
        self.assertTrue(dialog.ask_pass.isChecked())
        self.assertEqual(dialog.server_password.echoMode(), QLineEdit.EchoMode.Password)
        dialog.server_password.setText(self.password)
        self.assertTrue(dialog.ask_pass.isHidden())
        dialog.nick_password.setText("outra-senha")
        dialog.validate()
        p = dialog.result_profile
        self.assertTrue(p.saved_pass)
        self.assertFalse(p.ask_pass)
        key = secret_id(p, "pass")
        self.assertEqual(self.vault[key], self.password)
        export_profiles([p], self.folder / "export.json")
        exported = (self.folder / "export.json").read_text()
        for field in ("saved_pass", "ask_pass", "conta/rede", "outra-senha"):
            self.assertNotIn(field, exported)
        keep = ProfileDialog(self.w, p)
        self.assertFalse(keep.server_password.text())
        keep.validate()
        self.assertTrue(keep.result_profile.saved_pass)
        self.assertEqual(self.vault[key], self.password)
        change = ProfileDialog(self.w, p)
        change.server_password.setText("nova")
        change.validate()
        self.assertEqual(self.vault[key], "nova")
        forget = ProfileDialog(self.w, p)
        forget.forget_pass.setChecked(True)
        self.assertFalse(forget.server_password.isEnabled())
        self.assertFalse(forget.ask_pass.isHidden())
        forget.ask_pass.setChecked(True)
        forget.validate()
        self.assertFalse(forget.result_profile.saved_pass)
        self.assertTrue(forget.result_profile.ask_pass)
        self.assertEqual(self.vault, {secret_id(p, "nick"): "outra-senha"})
        self.warn.assert_not_called()

    def test_server_password_is_bound_to_profile_host_and_port(self):
        p = replace(self.p, saved_pass=True, ask_pass=False)
        key = secret_id(p, "pass")
        for change in (dict(id="another"), dict(host="outro.example.org"), dict(port=6697)):
            self.assertNotEqual(key, secret_id(replace(p, **change), "pass"))
        self.assertEqual(key, secret_id(replace(p, nick="outro", oper_user="admin"), "pass"))
        for change in ("host", "port", "tls"):
            editor = ProfileDialog(self.w, p)
            if change == "host":
                editor.fields["host"].setText("outra.example.org")
            elif change == "port":
                editor.port.setValue(6697)
            else:
                editor.tls.setChecked(False)
            editor.validate()
            self.assertFalse(editor.result_profile.saved_pass)
        self.backend.get_password.assert_not_called()

    def test_sasl_prompt_cannot_override_remembered_pass(self):
        p = self.w.profiles[0]
        p.sasl_user, p.ask_pass, p.saved_pass = "login", False, True
        self.vault[secret_id(p, "pass")] = self.password
        dialog = CredentialsDialog(self.w, p, False)
        dialog.sasl.setText("temporária")
        with patch("nexusirc.app.CredentialsDialog", return_value=dialog) as prompt, \
                patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.w.connect_current()
        prompt.assert_called_once_with(self.w, p, False)
        self.assertEqual(self.conn.call_args.args[1:3], (self.password, "temporária"))
        self.backend.set_password.assert_not_called()

    def test_cancel_neither_saves_nor_connects(self):
        dialog = CredentialsDialog(self.w, self.p, True)
        dialog.password.setText(self.password)
        dialog.remember_pass.setChecked(True)
        cancel = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Cancel)
        self.assertEqual(cancel.text(), "Cancelar")
        QTimer.singleShot(0, cancel.click)
        with patch("nexusirc.app.CredentialsDialog", return_value=dialog):
            self.w.connect_current()
        self.conn.assert_not_called()
        self.backend.set_password.assert_not_called()
        self.assertFalse(load_profiles()[0].saved_pass)

    def test_no_plaintext_or_unintended_login_if_keyring_unavailable(self):
        p = self.w.profiles[0]
        p.ask_pass, p.saved_pass = False, True
        self.w.connect_current()
        self.assertIn("PASS / ZNC", self.warn.call_args.args[2])
        self.backend.get_password.side_effect = RuntimeError("blocked")
        self.w.connect_current()
        self.assertIn("chaveiro", self.warn.call_args.args[2])
        self.backend.set_password.side_effect = RuntimeError("blocked")
        editor = ProfileDialog(self.w, p)
        editor.server_password.setText(self.password)
        editor.validate()
        self.assertIsNone(editor.result_profile)
        self.assertNotIn("conta/rede", (self.folder / "profiles.json").read_text())
        self.assertNotIn("conta/rede", str(self.warn.call_args_list))
        self.conn.assert_not_called()

    def test_rejects_invalid_credentials_and_plaintext_transport(self):
        for password, tls in ((self.password, False), ("x" * 510, True), ("bad\r\nQUIT", True)):
            editor = ProfileDialog(self.w, self.p)
            editor.server_password.setText(password)
            editor.tls.setChecked(tls)
            editor.validate()
            self.assertIsNone(editor.result_profile)
        self.backend.set_password.assert_not_called()
        p = self.w.profiles[0]
        p.tls, p.ask_pass, p.saved_pass = False, False, True
        self.w.connect_current()
        self.backend.get_password.assert_not_called()
        self.conn.assert_not_called()
        self.assertIn("TLS", self.warn.call_args.args[2])
