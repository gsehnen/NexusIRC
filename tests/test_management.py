"""Profile removal and log deletion use isolated files and a fake keyring."""
from dataclasses import replace
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QMessageBox

from nexusirc.app import MainWindow, ProfileDialog, STATUS
from nexusirc.auth import KeyringError, forget_profile, secret_id
from nexusirc.config import Profile, load_profiles, save_profiles
from nexusirc.logs import LogsDialog
from nexusirc.protocol import DEFAULT_QUIT, clean_text, command_line, parse
from nexusirc.theme import DARK


class ManagementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(DARK)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for name in ("ROOT", "DATA"):
            self.stub("nexusirc.config." + name, self.folder)
        self.forget = self.stub("nexusirc.app.forget_profile")
        self.question = self.stub("nexusirc.app.QMessageBox.question")
        self.question.return_value = QMessageBox.StandardButton.Yes
        self.warning = self.stub("nexusirc.app.QMessageBox.warning")
        self.profile = Profile(name="Rede A", nick="Eu", host="irc.local", aliases={"oi": "olá"})
        self.pid = self.profile.id
        save_profiles([self.profile])
        self.w = MainWindow()
        self.addCleanup(self.w.close)
        self.w.show()
        self.s = self.w.sessions[self.pid]
        self.s.client = Mock(thread=None)
        self.s.token = object()
        self.w.on_status(self.pid, self.s.token, "online", True)
        self.db = self.w.history

    def stub(self, name, *args):
        p = patch(name, *args)
        self.addCleanup(p.stop)
        return p.start()

    def test_search_and_removal_treat_special_characters_literally(self):
        term = "O'Neil %_"
        for target, body in (("#um", term), ("#um", "O'Neil abc"), ("#dois", term)):
            self.db.add(self.pid, target, "10:30", "Ana", body)
        filters = (self.pid, "#um", term.lower())
        self.assertEqual([row[-1] for row in self.db.search(*filters)], [term])
        count, last_id = self.db.deletion_scope(*filters)
        self.assertEqual(count, 1)
        self.assertEqual(self.db.clear(*filters, last_id), 1)
        self.assertEqual(self.db.deletion_scope(self.pid, "", "")[0], 2)

    def test_quit_message_default_profile_and_command_override(self):
        self.assertIn("NexusIRC", clean_text(DEFAULT_QUIT))
        self.assertEqual(command_line("/quit"), ("QUIT :" + DEFAULT_QUIT, None))
        self.assertEqual(command_line("/quit Até!", quit_message="outra"), ("QUIT :Até!", None))
        editor = ProfileDialog(self.w, self.s.profile)
        editor.fields["quit_message"].setText("á" * 260)
        editor.validate()
        self.warning.assert_called_once()
        self.assertIsNone(editor.result_profile)
        editor.fields["quit_message"].setText("Até logo, turma!")
        editor.validate()
        with patch("nexusirc.app.ProfileDialog", return_value=editor), patch.object(editor, "exec", return_value=1):
            self.w.edit_profile()
        self.assertEqual(load_profiles()[0].quit_message, "Até logo, turma!")
        self.w.entry.setText("/quit")
        self.w.submit()
        self.s.client.send.assert_called_once_with("QUIT :Até logo, turma!")
        self.assertFalse(self.s.ready)
        self.assertFalse(self.s.running())

    def test_disconnect_button_and_window_close(self):
        token = self.s.token
        self.w.disconnect_btn.click()
        self.s.client.stop.assert_called_once_with(DEFAULT_QUIT)
        self.w.on_status(self.pid, token, "resposta tardia", True)
        self.assertFalse(self.s.ready)
        other = self.w.add_profile(Profile(quit_message="Tchau!"))
        other.client = Mock(thread=None)
        self.w.close()
        other.client.stop.assert_called_once_with("Tchau!")

    def test_cancel_or_failed_save_preserves_the_profile(self):
        self.question.return_value = QMessageBox.StandardButton.No
        self.w.remove_network(self.s)
        self.assertEqual(self.question.call_args.args[-1], QMessageBox.StandardButton.No)
        self.question.return_value = QMessageBox.StandardButton.Yes
        with patch("nexusirc.app.save_profiles", side_effect=OSError("falha")):
            self.w.remove_network(self.s)
        self.warning.assert_called_once()
        self.assertEqual(load_profiles(), [self.profile])
        self.assertIs(self.w.active()[0], self.s)
        self.s.client.stop.assert_not_called()
        self.forget.assert_not_called()

    def test_remove_only_selected_network_and_ignore_late_messages(self):
        other = Profile(name="Rede B", host="irc.local")
        self.w.profiles.append(other)
        second = self.w.add_profile(other)
        self.w.persist()
        old = self.s.token
        self.w.on_message(self.pid, old, parse(":Ana!u@h PRIVMSG Eu :oi"))
        self.assertEqual(self.w.badge_count, 1)
        self.w.entry.setText("rascunho")
        self.w.remove_network(self.s)
        self.s.client.stop.assert_called_once_with(DEFAULT_QUIT)
        self.forget.assert_called_once_with(self.pid)
        self.assertEqual(load_profiles(), [other])
        self.assertEqual(self.w.active(), (second, STATUS))
        self.assertFalse(self.w.entry.text())
        self.assertEqual(self.w.tree.topLevelItemCount(), 1)
        self.assertEqual(self.w.badge_count, 0)
        self.w.on_message(self.pid, old, parse(":Ana!u@h PRIVMSG Eu :tarde"))
        self.w.on_status(self.pid, old, "offline", False)
        self.assertNotIn(self.pid, self.w.sessions)
        self.assertNotIn("tarde", self.w.chat.toPlainText())

    def test_remove_last_profile_keeps_saved_history_accessible_after_restart(self):
        self.s.profile.history = True
        self.w.add_row(self.s, "#canal", "Ana", "guardado", save=True)
        self.w.open_conv(self.s, "#canal")
        self.w.remove_network(self.s)
        self.assertEqual(load_profiles(), [])
        self.assertFalse(self.w.sessions)
        self.assertEqual(self.w.current, (None, None))
        self.assertIn("Bem-vindo", self.w.heading.text())
        self.assertFalse(self.w.entry.isEnabled())
        self.assertFalse(self.w.oper_action.isEnabled())
        self.assertTrue(self.w.logs_btn.isEnabled())
        self.w.close()
        reopened = MainWindow()
        self.addCleanup(reopened.close)
        logs = LogsDialog(reopened)
        self.assertEqual(logs.network.currentData(), self.pid)
        self.assertIn("removida", logs.network.currentText())
        self.assertEqual(logs.table.item(0, 3).text(), "guardado")
        logs.clear_btn.click()
        self.assertEqual(logs.table.rowCount(), 0)
        self.assertEqual(logs.network.count(), 0)
        self.assertFalse(reopened.history.archives())
        self.assertFalse(reopened.history.targets(self.pid))
        reopened.refresh_controls()
        self.assertFalse(reopened.logs_btn.isEnabled())

    def test_remove_offline_with_unavailable_keyring_shows_warning(self):
        self.w.on_status(self.pid, self.s.token, "offline", False)
        self.forget.side_effect = KeyringError("chaveiro bloqueado")
        self.w.remove_network(self.s)
        self.assertEqual(load_profiles(), [])
        self.assertIn("chaveiro", self.warning.call_args.args[2])
        self.assertFalse(self.w.logs_btn.isEnabled())

    def test_forget_credentials_by_profile_even_after_nick_changes(self):
        other = replace(self.profile, id="other")
        keys = [secret_id(self.profile, "nick"), secret_id(replace(self.profile, host="old"), "oper"),
                secret_id(self.profile, "pass"), secret_id(other, "pass"),
                secret_id(other, "nick"), "not-json", "[]"]
        items = [Mock() for _ in keys]
        for item, key in zip(items, keys):
            item.get_attributes.return_value = {"username": key}
        with patch("keyring.backends.SecretService.Keyring") as backend:
            collection = backend.return_value.get_preferred_collection.return_value
            collection.search_items.return_value = items
            forget_profile(self.pid)
            collection.search_items.assert_called_once_with({"service": "NexusIRC"})
            collection.connection.close.assert_called_once()
        for i, item in enumerate(items):
            self.assertEqual(item.delete.call_count, int(i < 3))
            item.get_secret.assert_not_called()

    def test_clean_memory_only_preserves_chat_and_does_not_create_database(self):
        self.w.open_conv(self.s, "Ana")
        self.w.add_row(self.s, "Ana", "Ana", "oi", save=True)
        dialog = LogsDialog(self.w)
        self.question.return_value = QMessageBox.StandardButton.No
        dialog.clear_btn.click()
        self.assertEqual(len(self.s.logs), 1)
        self.assertEqual(self.question.call_args.args[-1], QMessageBox.StandardButton.No)
        self.question.return_value = QMessageBox.StandardButton.Yes
        dialog.clear_btn.click()
        self.assertFalse(self.s.logs)
        self.assertFalse(dialog.clear_btn.isEnabled())
        self.assertFalse(self.db.exists())
        self.assertIn("oi", self.w.chat.toPlainText())

    def test_filtered_cleanup_all_pages_and_new_messages_are_kept(self):
        for i in range(110):
            self.db.add(self.pid, "#sala", "10:00", "Ana", f"\x0302Ação {i}")
        self.db.add(self.pid, "#sala", "10:00", "Bia", "manter")
        self.db.add(self.pid, "#outra", "10:00", "Ana", "ação")
        self.db.add("outra", "#sala", "10:00", "Ana", "ação")
        self.w.add_row(self.s, "#sala", "Ana", "ação", save=True)
        self.w.add_row(self.s, "#outra", "Ana", "ação", save=True)
        dialog = LogsDialog(self.w)
        dialog.target.setCurrentIndex(dialog.target.findData("#sala"))
        dialog.query.setText("AÇÃO")
        dialog.search.click()
        dialog.next.click()
        self.assertEqual(dialog.table.rowCount(), 11)

        def confirm(parent, title, prompt, *args):
            self.assertIn("111", prompt)
            self.assertIn("#sala", prompt)
            self.assertIn("Rede A", prompt)
            self.db.add(self.pid, "#sala", "10:01", "Ana", "ação nova")
            self.w.add_row(self.s, "#sala", "Ana", "ação", save=True)
            return QMessageBox.StandardButton.Yes
        self.question.side_effect = confirm
        dialog.clear_btn.click()
        self.assertEqual(dialog.page, 0)
        self.assertEqual(dialog.table.rowCount(), 2)
        self.assertEqual(dialog.target.currentData(), "#sala")
        self.assertEqual(len(self.s.logs), 2)
        self.assertEqual([row[-1] for row in self.db.search(self.pid, "#sala", "")], ["ação nova", "manter"])
        self.assertEqual(len(self.db.search(self.pid, "#outra", "")), 1)
        self.assertEqual(len(self.db.search("outra", "#sala", "")), 1)

    def test_database_failure_keeps_memory_and_compaction_reclaims_space(self):
        self.w.add_row(self.s, "#sala", "Bia", "teste", save=True)
        with self.db.connect() as db:
            db.executemany("INSERT INTO chat (profile,target,body) VALUES (?, ?, ?)",
                           [(self.pid, "#sala", "x" * 450)] * 2000)
        self.db.add("outra", "#sala", "10:30", "Ana", "guardada")
        dialog = LogsDialog(self.w)
        size = self.db.file_size()
        with patch.object(self.db, "clear", side_effect=sqlite3.OperationalError("locked")):
            dialog.clear_btn.click()
        self.warning.assert_called_once()
        self.assertTrue(self.s.logs)
        self.assertEqual(self.db.deletion_scope(self.pid, "", "")[0], 2000)
        dialog.clear_btn.click()
        self.assertLess(self.db.file_size(), size)
        self.assertFalse(self.s.logs)
        self.assertEqual(self.db.targets(self.pid), [])
        self.assertEqual(self.db.targets("outra"), ["#sala"])
