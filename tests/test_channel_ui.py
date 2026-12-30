import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, call, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, Qt, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox

from nexusirc.app import ALERTS, CommandDialog, MainWindow, ROLE, STATUS, WHOIS
from nexusirc.config import Profile
from nexusirc.protocol import parse
from nexusirc.richtext import web_links
from nexusirc.sharing import client_message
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

    def test_drafts_completion_and_reply_navigation(self):
        w, s = self.window, self.session
        self.receive(":Ana!a@h JOIN #lab", ":Anita!a@h JOIN #lab",
                     "@msgid=original :Ana!a@h PRIVMSG #lab :pergunta")
        w.entry.setText("an")
        for expected in ("Ana: ", "Anita: "):
            QTest.keyClick(w.entry, Qt.Key.Key_Tab)
            self.assertEqual(w.entry.text(), expected)
        w.entry.clear()
        conv = s.convs["#lab"]
        source = conv.ids["original"]
        w.start_reply(QUrl(f"raw:{source}"))
        w.entry.insert("sim")
        w.open_conv(s, "Bia")
        self.assertEqual(w.entry.text(), "")
        w.entry.setText("outro")
        w.open_conv(s, "#lab")
        self.assertEqual(w.entry.text(), "sim")
        self.assertIn("pergunta", w.reply_label.text())
        s.client.capabilities = {"message-tags"}
        w.submit()
        s.client.send.assert_called_with("@+draft/reply=original PRIVMSG #lab :sim")
        self.receive("@+draft/reply=original :Anita!a@h PRIVMSG #lab :resposta")
        self.assertIn(f"jump:{source}", w.chat.toHtml())
        w.jump_to_source(source)
        self.assertIn("pergunta", w.chat.textCursor().selectedText())

    def test_reply_card_cancel_fallback_and_anchor_appearance(self):
        from PySide6.QtWidgets import QLabel
        w, s = self.window, self.session
        self.assertFalse(w.findChild(QLabel, "brandLogo").pixmap().isNull())
        self.receive(":Ana!a@h PRIVMSG #lab :original <seguro>")
        conv = s.convs["#lab"]
        source = conv.sources[id(conv.rows[-1])][2]
        link = QUrl(f"raw:{source}")
        w.entry.setText("resposta")
        w.start_reply(link)
        self.assertTrue(w.reply_box.isVisible())
        self.assertIn("&lt;seguro&gt;", w.reply_label.text())
        QTest.keyClick(w.entry, Qt.Key.Key_Escape)
        self.assertFalse(w.reply_box.isVisible())
        self.assertEqual(w.entry.text(), "resposta")
        w.start_reply(link)
        w.submit()
        s.client.send.assert_called_with("PRIVMSG #lab :Ana: resposta")
        self.assertEqual(conv.links[id(conv.rows[-1])], ("Ana · original <seguro>", source))
        self.assertFalse(w.reply_box.isVisible())
        formats = []
        block = w.chat.document().begin()
        while block.isValid():
            part = block.begin()
            while not part.atEnd():
                fmt = part.fragment().charFormat()
                if fmt.anchorHref() in (f"raw:{source}", f"jump:{source}"):
                    formats.append(fmt)
                part += 1
            block = block.next()
        self.assertGreaterEqual(len(formats), 2)
        self.assertFalse(any(fmt.fontUnderline() for fmt in formats))

    def test_list_topics_search_sort_double_click_and_refresh(self):
        self.submit("/list")
        self.session.client.send.assert_called_with("LIST")
        directory = self.window.directories[self.session.profile.id]
        self.receive(":irc 321 eu Channel :Users Name", ":irc 322 eu #geral 11 :Café e conversa",
                     ":irc 322 eu #linux 2 :Linux", ":irc 322 eu #vazio 0 :",
                     ":irc 322 eu #LINUX 3 :Linux e redes", ":irc 323 eu :fim")
        from PySide6.QtGui import QPalette
        directory.table.ensurePolished()
        palette = directory.table.palette()
        self.assertEqual(palette.color(QPalette.ColorRole.AlternateBase).name(), "#1b2535")
        self.assertEqual(palette.color(QPalette.ColorRole.Highlight).name(), "#344c65")
        self.assertEqual(directory.filter.rowCount(), 3)
        self.assertEqual(directory.filter.index(0, 1).data(), 11)
        self.assertIn("Sem tópico", [directory.filter.index(i, 2).data() for i in range(3)])
        directory.search.setText("REDES")
        self.assertEqual(directory.filter.rowCount(), 1)
        index = directory.filter.index(0, 2)
        viewport = directory.table.viewport()
        pos = directory.table.visualRect(index).center()
        QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=pos)
        QTest.mouseDClick(viewport, Qt.MouseButton.LeftButton, pos=pos)
        self.session.client.send.assert_called_with("JOIN #linux")
        self.assertFalse(directory.isVisible())
        self.submit("/list #novo")
        self.session.client.send.assert_called_with("LIST #novo")
        self.assertEqual(directory.model.rowCount(), 0)
        self.submit("/list")
        self.assertTrue(directory.pending)
        self.receive(":irc 323 eu :fim")
        self.assertIn("0 canais", directory.status.text())
        self.window.disconnected(self.session)
        self.assertNotIn(self.session.profile.id, self.window.directories)

    def test_persistent_color_messages_actions_services_and_reset(self):
        from PySide6.QtCore import QSettings
        w = self.window
        with tempfile.TemporaryDirectory() as temp:
            w.preferences = QSettings(str(Path(temp) / "appearance.ini"), QSettings.Format.IniFormat)
            w.color_btn.menu().actions()[4].trigger()
            self.assertEqual(w.message_color, 4)
            self.assertEqual(w.color_btn.text(), "Cor padrão · 04")
            self.assertIn("salva", w.statusBar().currentMessage())
            w.preferences.sync()
            self.assertEqual(QSettings(w.preferences.fileName(), QSettings.Format.IniFormat).value("messageColor", type=int), 4)
            self.submit(",12 pessoas")
            self.session.client.send.assert_called_with("PRIVMSG #lab :\x0304\x02\x02,12 pessoas")
            self.submit("/me sorri")
            self.session.client.send.assert_called_with("PRIVMSG #lab :\x01ACTION \x0304sorri\x01")
            self.submit("/msg NickServ HELP")
            self.session.client.send.assert_called_with("PRIVMSG NickServ :HELP")
            w.color_btn.menu().actions()[-1].trigger()
            self.submit("normal")
            self.session.client.send.assert_called_with("PRIVMSG #lab :normal")
            self.assertEqual(w.away_btn.geometry().center().y(), w.format_btn.geometry().center().y())

    def test_masks_modes_card_moderation_and_seen(self):
        from nexusirc.conversation import mask_preview
        w, s = self.window, self.session
        s.profile.history = False
        self.receive(":Ana!a@teste.net JOIN #lab", ":irc 353 eu = #lab :eu Ana Bia",
                     ":irc 366 eu #lab :fim", ":irc 324 eu #lab +nt", ":Drak MODE #lab +o Ana")
        conv = s.convs["#lab"]
        self.assertIn("(1): Ana", mask_preview(s, conv, "*!*@teste.net"))
        self.assertIn("Sem ident/host: 1", mask_preview(s, conv, "*!*@teste.net"))
        with patch.object(QMessageBox, "information") as info:
            w.inspect_modes(s, "#lab")
            self.assertIn("Tópico protegido", info.call_args.args[2])
        self.assertIn("Ana", s.moderation["#lab"][-1])
        self.submit("/visto ana")
        self.assertIn("Ana entrou", conv.rows[-1][2])
        w.user_card(s, "Ana")
        self.receive(":irc 330 eu Ana conta :identificada")
        self.assertIn(("Em comum", "#lab · @Ana"), s.whois[-1].details)
        self.assertIn(("Conta", "conta"), s.whois[-1].details)

    def test_recap_and_mute_options(self):
        w, s = self.window, self.session
        self.receive(":znc BATCH +x znc.in/playback #lab",
                     "@batch=x :Ana!a@h PRIVMSG #lab :eu, oi",
                     "@batch=x :Ana!a@h TOPIC #lab :novo", ":znc BATCH -x")
        conv = s.convs["#lab"]
        summary, source = conv.links[id(conv.rows[-1])]
        self.assertEqual(summary, "1 mensagem · 1 menção · 1 mudança de tópico")
        self.assertIsNotNone(source)
        menu = QMenu()
        w.channel_actions(menu, s, "#lab")
        mute = next(a.menu() for a in menu.actions() if a.text() == "Silenciar canal")
        w.open_conv(s, "Bia")
        mute.actions()[0].trigger()
        self.receive(":Ana!a@h PRIVMSG #lab :eu, oi")
        self.assertEqual(conv.attention, 0)
        mute.actions()[1].trigger()
        self.receive(":Ana!a@h PRIVMSG #lab :eu, oi")
        self.assertGreater(conv.attention, 0)

    def test_clipboard_private_and_external_link(self):
        from PySide6.QtCore import QTimer
        from nexusirc.conversation import confirm_link
        w, s = self.window, self.session
        self.receive(":Ana!a@h PRIVMSG eu :texto reservado")
        w.open_conv(s, "Ana")
        w.chat.setTextCursor(w.chat.document().find("texto reservado"))
        w.chat.copy()
        w.open_conv(s, "#lab")
        w.entry.paste()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as prompt:
            w.submit()
            self.assertIn("Ana", prompt.call_args.args[2])
            self.assertEqual(w.entry.text(), "texto reservado")
        details = []
        def copy_address():
            box = QApplication.activeModalWidget()
            details.append(box.text())
            next(button for button in box.buttons() if button.text() == "Copiar endereço").click()
        QTimer.singleShot(0, copy_address)
        self.assertFalse(confirm_link(w, "example.org", "https://example.org/teste"))
        self.assertIn("<b>example.org</b>", details[0])
        self.assertEqual(QApplication.clipboard().text(), "https://example.org/teste")

    def test_names_summary_once_per_join_while_members_keep_updating(self):
        self.receive(":irc 353 eu = #lab :eu @Ana", ":irc 353 eu = #lab :Bia",
                     ":irc 366 eu #lab :fim", ":irc MODE #lab -o Ana")
        for _ in range(4):
            self.receive(":irc 353 eu = #lab :eu +Ana Bia", ":irc 366 eu #lab :fim")
        self.assertEqual(self.window.chat.toPlainText().count("Usuários em #lab"), 1)
        self.assertEqual(self.session.convs["#lab"].nicks["ana"], "+Ana")
        self.receive(":eu!u@h PART #lab", ":eu!u@h JOIN #lab",
                     ":irc 353 eu = #lab :eu Ana", ":irc 366 eu #lab :fim")
        self.assertIn("2 no total", self.window.chat.toPlainText())

    def test_invite_mode_and_names_summary(self):
        self.receive(":irc 353 eu = #lab :eu @Ana drak", ":irc 366 eu #lab :fim",
                     ":NexusIRC!s@h MODE #lab +q-v drak Ana", ":Ana!a@h INVITE eu :#outro")
        text = self.window.chat.toPlainText()
        self.assertIn("3 no total", text)
        self.assertIn("NexusIRC aplicou o modo +q (owner) em drak", text)
        self.assertIn("NexusIRC removeu o modo -v (voice) em Ana", text)
        self.assertIn("Ana convidou eu para #outro", self.session.convs[self.session.key(ALERTS)].rows[-1][2])

    def test_network_help_and_presence_go_to_their_views(self):
        from nexusirc.app import HELP, informational
        self.receive(":irc 704 eu NICK :Sintaxe de NICK", ":irc 705 eu NICK :Escolha o apelido",
                     ":irc 706 eu NICK :Fim", ":irc 730 eu :Ana,Bia", ":irc 341 eu Ana #lab")
        self.assertTrue(informational(HELP))
        self.assertEqual(len(self.session.convs[self.session.key(HELP)].rows), 3)
        alerts = self.session.convs[self.session.key(ALERTS)].rows
        self.assertIn("Ana, Bia · online", alerts[-2][2])
        self.assertIn("Convite enviado a Ana", alerts[-1][2])
        self.assertEqual(self.window.active()[1], "#lab")

    def test_legacy_playback_and_combined_signals(self):
        s = self.session
        for batch in (False, True):
            self.receive(":***!znc@znc.in PRIVMSG #lab :Buffer Playback...")
            if batch:
                self.receive(":znc.in BATCH +id znc.in/playback #lab")
            tag = "@batch=id " if batch else ""
            self.receive(f"{tag}:Ana!u@h PRIVMSG #lab :eu, antiga",
                         ":***!znc@znc.in PRIVMSG #lab :Playback Complete.")
            if batch:
                self.receive(":znc.in BATCH -id")
            self.assertEqual(s.convs["#lab"].attention, 0)
        self.receive(":***!znc@znc.in PRIVMSG #lab :Reprodução de buffer...",
                     ":Ana!u@h PRIVMSG #lab :outra antiga",
                     ":***!znc@znc.in PRIVMSG #lab :Reprodução completa.")
        self.assertEqual(self.window.chat.toPlainText().count("Você parou aqui"), 3)

    def test_time_only_history_marker_before_live_or_after_quiet(self):
        self.receive("@time=2026-12-29T15:00:00Z :znc 001 eu :Welcome",
                     "@time=2026-12-28T10:00:00Z :Ana!a@h PRIVMSG #lab :eu, antiga",
                     "@time=2026-12-29T15:00:03Z :Ana!a@h PRIVMSG #lab :ao vivo")
        rows = self.session.convs["#lab"].rows
        self.assertTrue(any("Você parou aqui" in row[2] for row in list(rows)[-3:-1]))
        self.assertEqual(rows[-2][2], "Terça-feira, 29 de dezembro de 2026")
        self.assertEqual(rows[-1][2], "ao vivo")
        self.receive("@time=2026-12-28T12:00:00Z :Bia!a@h PRIVMSG eu :eu, privada antiga")
        QTest.qWait(1500)
        private = self.session.convs["bia"]
        self.assertIn("Você parou aqui", private.rows[-1][2])
        self.assertEqual(private.attention, 0)

    def test_filter_kicks_only_has_check_indicator(self):
        from nexusirc.icons import menu_icons
        menu = QMenu()
        self.window.channel_actions(menu, self.session, "#lab")
        real_kick = menu.addAction("Kick…")
        menu_icons(menu, True)
        filters = next(a.menu() for a in menu.actions() if a.text() == "Ocultar eventos")
        kick = next(a for a in filters.actions() if a.text() == "Kicks")
        self.assertTrue(kick.isCheckable())
        self.assertTrue(kick.icon().isNull())
        self.assertFalse(real_kick.icon().isNull())

    def test_playback_marker_and_live_attention(self):
        w, s = self.window, self.session
        self.receive(":irc BATCH +xyz znc.in/playback #lab",
                     "@batch=xyz :Ana!u@h PRIVMSG #lab :eu, mensagem antiga",
                     ":irc BATCH -xyz")
        conv = s.convs["#lab"]
        self.assertTrue(conv.rows[-2][3])
        self.assertEqual(conv.rows[-1][2], "Você parou aqui · fim do histórico")
        self.assertEqual(conv.attention, 0)
        w.open_conv(s, STATUS)
        self.receive(":Ana!u@h PRIVMSG #lab :eu, mensagem atual")
        self.assertEqual(conv.attention, 1)

    def test_filter_raw_and_channel_links(self):
        w, s = self.window, self.session
        raw = "@time=2026-01-01T12:00:00Z :Ana!u@h JOIN #lab"
        with patch.object(w, "persist"):
            w.set_event_filter(s, "#lab", "JOIN", True)
            self.receive(raw)
            self.assertNotIn("Ana entrou", w.chat.toPlainText())
            self.assertIn("ana", s.convs["#lab"].nicks)
            w.set_event_filter(s, "#lab", "JOIN", False)
        row = s.convs["#lab"].rows[-1]
        kind, line, source = s.convs["#lab"].sources[id(row)]
        self.assertEqual((kind, line), ("JOIN", raw))
        with patch.object(QMessageBox, "exec", autospec=True) as show:
            w.show_original(QUrl(f"raw:{source}"))
            show.assert_called_once()
        self.receive(":Ana!u@h PRIVMSG #lab :Venha para #ajuda.")
        url = QUrl(self.cursor_at("#ajuda").charFormat().anchorHref())
        self.assertEqual(url.scheme(), "channel")
        w.chat_link_clicked(url)
        s.client.send.assert_called_with("JOIN #ajuda")
        s.client.send.reset_mock()
        w.chat_link_clicked(QUrl("channel:%23lab"))
        s.client.send.assert_not_called()

    def test_quick_search_nick_and_oper_commands(self):
        from PySide6.QtWidgets import QDialog, QLineEdit, QListWidget
        w, s = self.window, self.session
        self.receive(":Ana!u@h JOIN #lab")
        def choose(dialog):
            dialog.findChild(QLineEdit).setText("anA")
            self.assertEqual(dialog.findChild(QListWidget).currentItem().text(), "Lab · Ana")
            return QDialog.DialogCode.Accepted
        with patch.object(QDialog, "exec", choose):
            w.quick_search()
        self.assertEqual(w.active()[1], "Ana")
        s.oper = True
        menu = w.build_nick_menu(s, "#lab", "Ana")
        oper = next(a.menu() for a in menu.actions() if a.text() == "IRCop")
        self.assertTrue({"KILL…", "GLINE…", "KLINE…", "SHUN…"} <= {a.text() for a in oper.actions()})
        dialog = CommandDialog(w, s, "#lab", "GLINE", "Ana")
        self.assertEqual(dialog.input.text(), "GLINE Ana <tempo> :<motivo>")
        dialog.close()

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

    def test_real_quit_reason_in_shared_channels_and_existing_private_only(self):
        s = self.session
        self.receive(":Ana!a@b JOIN #lab", ":eu!u@h JOIN #outro", ":Ana!a@b JOIN #outro",
                     ":eu!u@h JOIN #terceiro", ":Ana!a@b PRIVMSG eu :oi")
        self.window.open_conv(s, "#lab")
        before = set(s.convs)
        reason = "Quit: " + client_message()
        self.receive(f":Ana!a@b QUIT :{reason}")
        self.assertEqual(set(s.convs), before)
        for name in ("#lab", "#outro", "ana"):
            conv = s.convs[name]
            self.assertNotIn("ana", conv.nicks)
            self.assertEqual(conv.rows[-1][2], "Ana desconectou · " + reason)
        self.assertNotIn("desconectou", s.convs["#terceiro"].rows[-1][2])
        self.assertGreater(self.cursor_at("github.com").charFormat().fontWeight(), 500)
        self.assertEqual(self.cursor_at("/gsehnen/").charFormat().anchorHref(),
                         "https://github.com/gsehnen/NexusIRC")

    def test_part_and_quit_empty_or_ignored_reasons_still_update_membership(self):
        s = self.session
        s.profile.ignored = ["ana"]
        for event in ("QUIT", "QUIT :\x02\x0f", "QUIT :texto oculto", "PART #lab :texto oculto"):
            self.receive(":Ana!a@b JOIN #lab", f":Ana!a@b {event}")
            conv = s.convs["#lab"]
            self.assertNotIn("ana", conv.nicks)
            self.assertNotIn(" · ", conv.rows[-1][2])
        self.assertNotIn("texto oculto", self.window.chat.toPlainText())
        self.assertNotIn("ana", s.convs)
        self.receive(":Leo!u@h JOIN #lab", ":Leo!u@h PART #lab :Vou almoçar, até já!",
                     ":Bia!u@h JOIN #lab", ":Bia!u@h QUIT :Ping timeout: 90 seconds")
        self.assertIn("Leo saiu de #lab · Vou almoçar, até já!", self.window.chat.toPlainText())
        self.assertIn("Bia desconectou · Ping timeout: 90 seconds", self.window.chat.toPlainText())

    def test_kickban_keeps_mode_mask_actor_reason_and_server_time(self):
        s = self.session
        timestamp = "2025-02-10T10:05:00+00:00"
        tag = "@time=" + timestamp
        reason = "Pedido de Lia: \x0304\x02spam\x02 repetido\x0f <b>aviso</b>"
        self.receive(":Ana!a@b JOIN #lab",
                     f"{tag} :ChanServ!service@h MODE #lab +b *!*@exemplo",
                     f"{tag} :ChanServ!service@h KICK #lab Ana :{reason}",
                     f"{tag} :Lia!l@h MODE #lab -b *!*@exemplo")
        conv = s.convs["#lab"]
        self.assertNotIn("ana", conv.nicks)
        rows = list(conv.rows)[-3:]
        self.assertEqual([r[2] for r in rows], ["ChanServ aplicou o ban +b em *!*@exemplo",
                         "ChanServ removeu Ana de #lab (KICK) · " + reason, "Lia removeu o ban -b em *!*@exemplo"])
        self.assertEqual({r[0] for r in rows}, {datetime.fromisoformat(timestamp).astimezone().strftime("%H:%M")})
        self.assertGreater(self.cursor_at("spam").charFormat().fontWeight(), 500)
        self.assertIn("<b>aviso</b>", self.window.chat.toPlainText())
        self.assertFalse(self.window.mentions)

    def test_kicks_with_no_reason_and_own_kick_in_alerts(self):
        s = self.session
        self.receive(":Ana!a@b JOIN #lab", ":Leo!l@h KICK #lab Ana")
        self.assertEqual(s.convs["#lab"].rows[-1][2], "Leo removeu Ana de #lab (KICK)")
        self.receive(":Leo!l@h KICK #lab eu :\x02Atenção\x02 ao tópico")
        self.assertNotIn("#lab", s.convs)
        self.window.open_conv(s, ALERTS)
        self.assertIn("Leo removeu você de #lab (KICK) · Atenção ao tópico", self.window.chat.toPlainText())
        self.assertGreater(self.cursor_at("Atenção").charFormat().fontWeight(), 500)

    def test_channel_links_ask_before_opening_and_keep_channel_selected(self):
        w = self.window
        url = "https://example.org/guia?canal=1&modo=2#dicas"
        with patch("nexusirc.app.QDesktopServices.openUrl", return_value=True) as browser, \
                patch("nexusirc.app.confirm_link", side_effect=[False, True]) as question:
            self.receive(f":Ana!a@h PRIVMSG #lab :Visite ({url}). Ou www.example.org!")
            browser.assert_not_called()
            question.assert_not_called()
            cursor = self.cursor_at("guia")
            self.assertEqual(cursor.charFormat().anchorHref(), url)
            self.assertFalse(cursor.charFormat().fontUnderline())
            self.assertFalse(self.cursor_at("). Ou").charFormat().isAnchor())
            self.assertEqual(self.cursor_at("www.example.org").charFormat().anchorHref(), "https://www.example.org")
            pos = w.chat.cursorRect(cursor).center()
            QTest.mouseClick(w.chat.viewport(), Qt.MouseButton.LeftButton, pos=pos)
            self.assertEqual(question.call_args.args[1], "example.org")
            self.assertIn(url, question.call_args.args[2])
            browser.assert_not_called()
            QTest.mouseClick(w.chat.viewport(), Qt.MouseButton.LeftButton, pos=pos)
            browser.assert_called_once_with(QUrl(url))
            self.assertEqual(w.active()[1], "#lab")
            self.session.client.send.assert_not_called()

    def test_click_channel_topic_with_and_without_formatting(self):
        w = self.window
        self.assertFalse(w.subtitle.openExternalLinks())
        self.assertFalse(w.chat.openExternalLinks())
        with patch("nexusirc.app.QDesktopServices.openUrl", return_value=True) as browser, \
                patch("nexusirc.app.confirm_link", side_effect=[False, True]) as question:
            self.receive(":irc 332 eu #lab :https://exemplo.org/teste <b>texto</b>")
            self.assertIn("&lt;b&gt;texto&lt;/b&gt;", w.subtitle.text())
            self.assertEqual(self.cursor_at("exemplo.org/teste").charFormat().anchorHref(),
                             "https://exemplo.org/teste")
            QTest.mouseClick(w.subtitle, Qt.MouseButton.LeftButton, pos=QPoint(12, w.subtitle.height() // 2))
            self.assertIn("https://exemplo.org/teste", question.call_args.args[2])
            browser.assert_not_called()
            self.receive(":Ana!a@h TOPIC #lab :\x0304www.\x02exemplo\x02.org/novo\x0f.")
            w.render()
            self.app.processEvents()
            QTest.mouseClick(w.subtitle, Qt.MouseButton.LeftButton, pos=QPoint(12, w.subtitle.height() // 2))
            browser.assert_called_once_with(QUrl("https://www.exemplo.org/novo"))
            self.assertEqual(question.call_count, 2)
            self.receive(":Ana!a@h TOPIC #lab :Tópico sem link")
            self.assertEqual(w.subtitle.textFormat(), Qt.TextFormat.PlainText)

    def test_topic_metadata_survives_switches_and_uses_set_time_instead_of_join_time(self):
        w, s = self.window, self.session
        when = datetime(2022, 12, 25, 14, 37)
        reply = f"@time=2026-01-03T12:00:00Z :irc 333 eu #LAB Ana!user@host {int(when.timestamp())}"
        self.receive(":irc 332 eu #lab :\x02Olá\x02 https://exemplo.org", reply, reply)
        info = "Tópico definido por Ana · 25/12/2022 14:37"
        self.assertTrue(w.topic_details.isVisible())
        self.assertEqual(w.topic_details.text(), info)
        self.assertEqual(w.chat.toPlainText().count(info), 1)
        self.assertNotIn("user@host", w.chat.toPlainText())
        self.assertIn('href="https://exemplo.org"', w.subtitle.text())
        self.receive(":eu!u@h JOIN #outro", ":irc 332 eu #outro :Outro tópico")
        self.assertTrue(w.topic_details.isHidden())
        w.open_conv(s, "#lab")
        w.toggle_theme()
        self.assertEqual(w.topic_details.text(), info)
        self.assertTrue(w.topic_details.isVisible())
        w.open_conv(s, "Ana")
        self.assertTrue(w.topic_details.isHidden())
        w.open_conv(s, "#lab")
        w.on_status(s.profile.id, s.token, "Desconectado", False)
        self.assertTrue(w.topic_details.isHidden())
        self.assertFalse(s.convs["#lab"].topic_info)

    def test_live_topic_time_and_removal(self):
        w = self.window
        stamp = "2025-03-01T01:15:59+00:00"
        self.receive(":irc 332 eu #lab :Mesmo título", ":irc 333 eu #lab Leo 1600000000",
                     f"@time={stamp} :Bia!u@host TOPIC #lab :Mesmo título")
        local = datetime.fromisoformat(stamp).astimezone().strftime("%d/%m/%Y %H:%M")
        self.assertEqual(w.topic_details.text(), f"Tópico definido por Bia · {local}")
        self.assertIn(f"{local} · Mesmo título", w.chat.toPlainText())
        self.receive(":Ana!u@h TOPIC #lab :Alterado sem data")
        self.assertEqual(w.topic_details.text(), "Tópico definido por Ana")
        self.receive(":Ana!u@h TOPIC #lab :", ":irc 333 eu #lab Antigo 1600000000")
        self.assertTrue(w.topic_details.isHidden())
        self.assertEqual(w.subtitle.text(), "Canal sem tópico")
        self.assertNotIn("Antigo", w.chat.toPlainText())

    def test_missing_invalid_and_late_topic_metadata_never_invents_a_date(self):
        w = self.window
        self.receive(":irc 332 eu #lab :Olá")
        self.assertTrue(w.topic_details.isHidden())
        for value in ("", "0", "-1", "?", "9" * 100):
            self.receive(f":irc 333 eu #lab Ana!a@b {value}")
            self.assertEqual(w.topic_details.text(), "Tópico definido por Ana")
        self.receive(":irc 331 eu #lab :No topic")
        self.assertTrue(w.topic_details.isHidden())
        self.receive(":eu!u@h PART #lab", ":irc 333 eu #lab Leo 1600000000")
        self.assertNotIn("#lab", self.session.convs)

    def test_formatted_addresses_survive_theme_change_and_inline_bold(self):
        self.submit(client_message())
        for _ in range(2):
            for part in ("nexusirc.gsehnen", ".gsehnen.com.br"):
                cursor = self.cursor_at(part)
                self.assertEqual(cursor.charFormat().anchorHref(), "https://nexusirc.gsehnen.com.br")
            self.assertGreater(self.cursor_at("github.com").charFormat().fontWeight(), 500)
            self.assertEqual(self.cursor_at("/gsehnen/").charFormat().anchorHref(),
                             "https://github.com/gsehnen/NexusIRC")
            self.window.toggle_theme()

    def test_exclude_unsupported_links_and_warn_on_browser_failure(self):
        w = self.window
        urls = ("file:///tmp/example", "javascript:alert(1)", "ftp://example.org",
                "https://", "https://user@host.test", "http://a.test:70000")
        self.assertEqual(list(web_links(" ".join(urls))), [])
        with patch("nexusirc.app.QDesktopServices.openUrl", return_value=False) as browser, \
                patch.object(QMessageBox, "warning") as warning, \
                patch("nexusirc.app.confirm_link", return_value=True) as question:
            for url in urls:
                w.subtitle.linkActivated.emit(url)
                w.chat.anchorClicked.emit(QUrl(url))
            question.assert_not_called()
            browser.assert_not_called()
            w.chat.anchorClicked.emit(QUrl("http://example.org/"))
            browser.assert_called_once()
            warning.assert_called_once()

    def test_balanced_url_punctuation_and_escaped_text(self):
        text = "Veja (https://example.org/wiki/IRC_(app)). <https://example.net/a?x=a&y=b>"
        self.assertEqual([href for _, _, href in web_links(text)],
                         ["https://example.org/wiki/IRC_(app)", "https://example.net/a?x=a&y=b"])
        self.receive(':Ana!a@h PRIVMSG #lab :<a href="nick:Outro">aqui</a> www.example.org')
        self.assertFalse(self.cursor_at("aqui").charFormat().isAnchor())
        self.assertEqual(self.cursor_at("www.example.org").charFormat().anchorHref(), "https://www.example.org")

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
            self.assertEqual([r[1] for r in w.history.last(s.profile.id, "#lab") if r[1] != "•"], ["^Ana", "+Nova"])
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
