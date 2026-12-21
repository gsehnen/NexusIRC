import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from nexusirc.app import CommandDialog, MainWindow, ROLE, STATUS, WHOIS
from nexusirc.config import Profile
from nexusirc.protocol import parse
from nexusirc.theme import DARK, nick_style


class ChannelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.app.setStyleSheet(DARK)
        with patch("nexusirc.app.load_profiles", return_value=[]):
            self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.window.show()
        self.session = self.window.add_profile(Profile(name="Lab", nick="eu"))
        self.session.client = Mock(thread=None)
        self.session.token = object()
        self.window.open_conv(self.session, STATUS)
        self.window.on_status(self.session.profile.id, self.session.token, "OK", True)
        self.receive(":eu!u@h JOIN #lab")
        self.session.client.send.assert_called_once_with("MODE #lab")
        self.session.client.send.reset_mock()

    def receive(self, *lines):
        for line in lines:
            self.window.on_message(self.session.profile.id, self.session.token, parse(line))
        self.app.processEvents()

    def submit(self, text):
        self.window.entry.setText(text)
        self.window.submit()

    def cursor_at(self, text):
        cursor = self.window.chat.document().find(text)
        self.assertFalse(cursor.isNull(), text)
        cursor.setPosition(cursor.selectionStart() + 1)
        return cursor

    def test_icon_and_settings(self):
        w = self.window
        self.assertFalse(w.windowIcon().pixmap(64, 64).isNull())
        self.assertFalse(hasattr(w, "service_btn"))
        self.assertEqual(w.oper_action.text(), "IRCop…")
        self.assertIn(w.oper_action, w.settings.actions())
        dialog = CommandDialog(w, self.session, "#lab")
        self.assertEqual(dialog.channel, "#lab")
        self.assertEqual(dialog.group.count(), 1)
        dialog.close()

    def test_click_sender_and_receive_result_in_whois_view(self):
        w, s = self.window, self.session
        self.receive(":irc 353 eu = #lab :eu @+Ana[BR]!u@host",
                     ":irc 366 eu #lab :done",
                     ':Ana[BR]!u@h PRIVMSG #lab :Oi <a href="nick:Outro">aqui</a>')
        pos = w.chat.cursorRect(self.cursor_at("@Ana[BR]")).center()
        self.assertFalse(self.cursor_at("aqui").charFormat().isAnchor())
        self.assertFalse(self.cursor_at("entrou").charFormat().isAnchor())
        w.chat_nick_clicked(QUrl("https://example.org"))
        w.chat_nick_clicked(QUrl("nick:Ana%0AQUIT"))
        QTest.mouseClick(w.chat.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        s.client.send.assert_called_once_with("WHOIS Ana[BR]")
        self.assertEqual(w.current[1], WHOIS + "Ana[BR]")
        w.open_conv(s, "#outro")
        self.receive(":irc 311 eu ana{br} ident host * :Ana <b>Silva</b>",
                     ":irc 312 eu ana{br} irc.local :Lab",
                     ":irc 319 eu ana{br} :@#lab +#outro",
                     ":irc 330 eu ana{br} ContaAna :logged in",
                     ":irc 317 eu ana{br} 3723 1700000000 :seconds idle",
                     ":irc 301 eu ana{br} :Volto logo",
                     ":irc 313 eu ana{br} :IRC Operator",
                     ":irc 671 eu ana{br} :secure",
                     ":irc 318 eu ana{br} :done")
        self.assertNotIn("WHOIS", w.chat.toPlainText())
        self.assertEqual(w.get_conv(s, WHOIS + "Ana[BR]").unread, 1)
        w.open_conv(s, "#lab")
        self.assertNotIn("ident@host", w.chat.toPlainText())
        w.open_conv(s, WHOIS + "Ana[BR]")
        for value in ("WHOIS · ana{br}", "ident@host", "Ana <b>Silva</b>", "@#lab +#outro",
                      "irc.local", "ContaAna", "01h 02min 03s", "Conectado desde",
                      "Volto logo", "IRC Operator", "TLS"):
            self.assertIn(value, w.chat.toPlainText())
        self.assertFalse(s.whois)
        self.assertEqual(s.client.send.call_count, 1)
        w.private_btn.click()
        self.assertEqual(w.current[1], "Ana[BR]")
        self.assertNotIn("ident@host", w.chat.toPlainText())

    def test_whois_error_timeout_and_disconnect(self):
        w, s = self.window, self.session
        self.submit("/whos sumiu")
        self.submit("/ww presente")
        self.assertEqual(s.client.send.call_args_list, [call("WHOIS sumiu"), call("WHOIS presente presente")])
        self.receive(":irc 311 eu presente ident host * :Teste",
                     ":irc 401 eu sumiu :No such nick", ":irc 318 eu sumiu :done",
                     ":irc 317 eu presente invalid 0 :idle", ":irc 318 eu presente :done")
        self.assertIn("ident@host", w.chat.toPlainText())
        w.open_conv(s, WHOIS + "sumiu")
        self.assertIn("Nick não encontrado", w.chat.toPlainText())
        self.assertFalse(s.whois)
        self.submit("/w lento")
        with patch("nexusirc.app.QTimer.singleShot") as timer:
            self.submit("/w demora")
            timer.call_args.args[-1]()
        self.assertIn("não concluiu", w.chat.toPlainText())
        w.on_status(s.profile.id, s.token, "offline", False)
        self.assertFalse(s.whois)

    def test_repeated_whois_reuses_nick_view_and_reports_unknown_server(self):
        w, s = self.window, self.session
        self.submit("/w Ana")
        w.open_conv(s, "#outro")
        self.submit("/ww Ana")
        self.receive(":irc 311 eu Ana ident host * :Primeira consulta",
                     ":irc 318 eu Ana :done", ":irc 402 eu Ana :No such server")
        self.assertIn("Servidor não encontrado", w.chat.toPlainText())
        self.assertIn("Primeira consulta", w.chat.toPlainText())
        w.open_conv(s, "#lab")
        self.assertNotIn("Primeira consulta", w.chat.toPlainText())
        self.assertNotIn("Servidor não encontrado", w.chat.toPlainText())
        self.assertFalse(s.whois)

    def test_rank_colors_in_both_themes(self):
        w = self.window
        names = ["~Dona", "&Admin", "@Oper", "%Half", "+Voz", "eu"]
        self.receive(":irc 353 eu = #lab :eu +Voz @+Oper &Admin %Half ~Dona", ":irc 366 eu #lab :done")
        self.submit("/clear")
        for nick in names[:-1]:
            self.receive(f":{nick[1:]}!u@h PRIVMSG #lab :oi")
        self.submit("olá")
        for dark in (True, False):
            if not dark:
                w.toggle_theme()
            colors = set()
            for i, name in enumerate(names):
                item = w.nicks.item(i)
                self.assertEqual(item.text(), name)
                color = item.foreground().color().name()
                colors.add(color)
                self.assertEqual(self.cursor_at(name).charFormat().foreground().color().name(), color)
            self.assertEqual(len(colors), len(names))
        w.nick_filter.setText("oper")
        self.assertEqual(w.nicks.count(), 1)
        self.assertEqual(w.nicks.item(0).data(ROLE), "Oper")
        self.assertIn("Oper", w.nick_model.stringList())

    def test_custom_prefixes_nick_changes_and_per_channel_history(self):
        w, s = self.window, self.session
        with tempfile.TemporaryDirectory() as temp, patch("nexusirc.config.DATA", Path(temp)):
            s.profile.history = True
            self.receive(":irc 005 eu PREFIX=(ov)^+ CHANTYPES=# :supported",
                         ":irc 353 eu = #lab :^+Ana eu", ":irc 366 eu #lab :done",
                         ":irc 353 eu = #outro :+Ana eu", ":irc 366 eu #outro :done",
                         ":Ana!u@h PRIVMSG #lab :primeira",
                         ":Ana!u@h PRIVMSG #outro :outra")
            self.assertEqual(w.nicks.item(0).foreground().color().name(), nick_style("o", True)[1])
            self.receive(":irc MODE #lab -o Ana", ":Ana!u@h NICK Nova",
                         ":Nova!u@h PRIVMSG #lab :segunda", ":irc MODE #lab +o Nova")
            self.assertEqual(w.nicks.item(0).text(), "^Nova")
            self.assertIn("+Nova", w.chat.toPlainText())
            w.open_conv(s, "#outro")
            self.assertEqual(w.nicks.item(0).text(), "+Nova")
            self.assertIn("+Ana", w.chat.toPlainText())
            self.submit("/w Nova")
            self.receive(":irc 311 eu Nova ident host * :Nome", ":irc 318 eu Nova :done")
            self.assertEqual([r[1] for r in w.history.last(s.profile.id, "#lab")], ["^Ana", "+Nova"])
            self.assertEqual(len(w.history.last(s.profile.id, "#outro")), 1)
            w.history.close()

    def test_shared_context_menu_and_double_click(self):
        w, s = self.window, self.session
        self.receive(":irc 353 eu = #lab :@Ana eu", ":irc 366 eu #lab :done",
                     ":Ana!u@h PRIVMSG #lab :oi")
        pos = w.chat.cursorRect(self.cursor_at("@Ana")).center()
        actions = []
        class TestMenu(QMenu):
            def exec(self, screen_pos):
                options = {a.text(): a for a in self.actions()}
                actions.append(list(options))
                options["WHOIS detalhado"].trigger()
        with patch("nexusirc.app.QMenu", TestMenu):
            w.chat_menu(pos)
            w.open_conv(s, "#lab")
            self.app.processEvents()
            w.nick_menu(w.nicks.visualItemRect(w.nicks.item(0)).center())
        self.assertEqual(actions[0], actions[1])
        self.assertTrue({"WHOIS", "Services", "CTCP", "Copiar nick", "Abrir PVT"} <= set(actions[0]))
        s.client.send.assert_called_with("WHOIS Ana Ana")
        w.open_conv(s, "#lab")
        w.nicks.itemDoubleClicked.emit(w.nicks.item(0))
        self.assertEqual(w.current[1], "Ana")
