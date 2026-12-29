import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch, call

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QMenu, QMessageBox

from nexusirc.aliases import AliasDialog, expand_alias, validate_alias
from nexusirc.app import OPER_STATUS, ALERTS, STATUS, WHOIS, CommandDialog, CredentialsDialog, MainWindow
from nexusirc.channel import member_actions
from nexusirc.config import Profile, load_profiles
from nexusirc.formatting import readable_color
from nexusirc.logs import LogsDialog
from nexusirc.protocol import clean_text, command_line, mentions, parse
from nexusirc.sidebar import GENERAL, BOTS, CHANNELS, PRIVATE
from nexusirc.theme import DARK


class FeatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(DARK)

    def setUp(self):
        if self.app.styleSheet() != DARK:
            self.app.setStyleSheet(DARK)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for target in ("ROOT", "DATA"):
            context = patch("nexusirc.config." + target, self.folder)
            context.start()
            self.addCleanup(context.stop)
        self.w = MainWindow()
        self.addCleanup(self.w.close)
        self.w.show()
        p = Profile(nick="MeuNick", name="Lab", host="localhost")
        self.w.profiles.append(p)
        self.s = self.w.add_profile(p)
        self.s.client = Mock(thread=None)
        self.s.token = object()
        self.w.open_conv(self.s, STATUS)
        self.w.on_status(p.id, self.s.token, "Conectado", True)
        self.receive(":MeuNick!u@h JOIN #Teste", ":Ana!a@b JOIN #Teste")
        self.c = self.w.get_conv(self.s, "#Teste")
        self.send = self.s.client.send
        self.send.reset_mock()

    def receive(self, *lines):
        for line in lines:
            self.w.on_message(self.s.profile.id, self.s.token, parse(line))
        self.app.processEvents()

    def submit(self, text):
        self.w.entry.setText(text)
        self.w.submit()

    def nick_menu(self):
        return self.w.build_nick_menu(self.s, self.c.name, "Ana")

    def actions(self, menu):
        return {a.text(): a for a in menu.actions()}

    def test_edit_profile_is_separate_from_connect(self):
        self.s.ready = False
        choices = []
        class CaptureMenu(QMenu):
            def exec(self, pos):
                choices.extend(a.text() for a in self.actions())
        with patch("nexusirc.app.QMenu", CaptureMenu):
            self.w.tree_menu(self.w.tree.visualItemRect(self.s.item).center())
        self.assertIn("Conectar", choices)
        self.assertIn("Editar perfil…", choices)
        with patch.object(self.w, "start") as start, patch("nexusirc.app.ProfileDialog") as editor:
            editor.return_value.exec.return_value = QDialog.DialogCode.Accepted
            editor.return_value.result_profile = replace(self.s.profile, nick="Novo")
            self.w.edit_profile()
            start.assert_not_called()
            self.assertEqual(load_profiles()[0].nick, "Novo")
            self.w.connect_current()
            editor.assert_called_once()
            start.assert_called_once_with(self.s, "", "")

    def test_edit_while_connected_and_transient_passwords(self):
        with patch("nexusirc.app.ProfileDialog") as editor, patch.object(self.w, "start") as start:
            editor.return_value.exec.return_value = QDialog.DialogCode.Accepted
            editor.return_value.result_profile = replace(self.s.profile, host="novo", ask_pass=True,
                                                         sasl_user="conta")
            self.w.edit_profile()
            self.assertEqual(self.s.profile.host, "localhost")
            start.assert_not_called()
            self.s.ready = False
            with patch("nexusirc.app.CredentialsDialog") as dialog:
                dialog.return_value.exec.return_value = QDialog.DialogCode.Accepted
                dialog.return_value.password.text.return_value = "pass-temporario"
                dialog.return_value.remember_pass.isChecked.return_value = False
                dialog.return_value.sasl.text.return_value = "sasl-temporario"
                self.w.connect_current()
            start.assert_called_once_with(self.s, "pass-temporario", "sasl-temporario")
            self.assertEqual(self.s.profile.host, "novo")
            self.assertNotIn("temporario", (self.folder / "profiles.json").read_text())

    def test_permissions_follow_own_modes_and_target_protection(self):
        def direct():
            return set(member_actions(self.s, self.c, "Ana"))
        self.assertNotIn("IRCd", self.actions(self.nick_menu()))
        self.receive(":srv MODE #Teste +v MeuNick")
        self.assertFalse(direct())
        self.receive(":srv MODE #Teste +h MeuNick")
        self.assertEqual(direct(), {"+v", "+b", "KICK"})
        self.receive(":srv MODE #Teste +o MeuNick")
        self.assertEqual(direct(), {"+o", "+h", "+v", "+b", "KICK"})
        self.receive(":srv MODE #Teste +a MeuNick")
        self.assertNotIn("+a", direct())
        self.receive(":srv MODE #Teste +q MeuNick")
        self.assertIn("+a", direct())
        self.assertNotIn("+q", direct())
        self.receive(":srv MODE #Teste +a Ana", ":srv MODE #Teste -qa MeuNick MeuNick")
        self.assertNotIn("KICK", direct())
        self.receive(":srv MODE #Teste -a+Q Ana")
        self.assertNotIn("KICK", direct())
        self.receive(":srv MODE #Teste -Q+o Ana")
        self.assertIn("-o", direct())
        self.assertNotIn("+o", direct())

    def test_direct_action_rechecks_after_confirmation(self):
        self.receive(":srv MODE #Teste +o MeuNick")
        ircd = self.actions(self.nick_menu())["IRCd"].menu()
        with patch("nexusirc.app.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.actions(ircd)["Dar voice"].trigger()
        self.send.assert_called_once_with("MODE #Teste +v Ana")
        def lose_status(*args):
            self.receive(":srv MODE #Teste -o MeuNick")
            return QMessageBox.StandardButton.Yes
        with patch("nexusirc.app.QMessageBox.question", side_effect=lose_status):
            self.actions(ircd)["Dar op"].trigger()
        self.assertNotIn(call("MODE #Teste +o Ana"), self.send.call_args_list)

    def test_services_use_configured_bot_and_own_authorization(self):
        self.s.profile.services["cs"] = "Canais"
        service = self.actions(self.nick_menu())["Services"].menu()
        actions = self.actions(service)
        with patch("nexusirc.app.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes), \
                patch("nexusirc.app.QInputDialog.getText", return_value=("motivo teste", True)):
            for action in ("Dar admin", "Dar op", "Kick…", "Kickban…"):
                actions[action].trigger()
            self.receive(":srv MODE #Teste +o Ana")
            self.actions(self.actions(self.nick_menu())["Services"].menu())["Remover op"].trigger()
        expected = ["PROTECT #Teste Ana", "OP #Teste Ana", "KICK #Teste Ana motivo teste",
                    "BAN #Teste Ana motivo teste", "DEOP #Teste Ana"]
        self.assertEqual(self.send.call_args_list, [call("PRIVMSG Canais :" + c) for c in expected])
        self.s.profile.tls = False
        self.assertFalse(self.actions(self.nick_menu())["Services (requer TLS)"].isEnabled())

    def test_topic_visible_query_fallback_and_permissions(self):
        self.assertTrue(self.w.topic_btn.isHidden())
        self.w.request_channel_info(self.s, self.c, "TOPIC")
        self.send.assert_called_once_with("TOPIC #Teste")
        self.receive(":srv 332 MeuNick #teste :\x0304Linux <b>Brasil</b>\x0f")
        self.assertIn(readable_color("#ff0000", "#181f2d"), self.w.subtitle.text())
        self.assertIn("Linux &lt;b&gt;Brasil&lt;/b&gt;", self.w.subtitle.text())
        self.assertIn("Tópico · Linux <b>Brasil</b>", self.w.chat.toPlainText())
        self.w.request_channel_info(self.s, self.c, "TOPIC")
        self.submit("/topic proibido")
        self.assertEqual(self.send.call_count, 1)
        self.receive(":srv 324 MeuNick #Teste +n")
        self.assertFalse(self.w.topic_btn.isHidden())
        with patch("nexusirc.app.TopicDialog") as editor:
            editor.return_value.input.text.return_value = "novo"
            editor.return_value.exec.return_value = QDialog.DialogCode.Accepted
            self.w.topic_btn.click()
        self.send.assert_called_with("TOPIC #Teste :novo")
        self.receive(":srv MODE #Teste +t", ":Ana!a@b TOPIC #Teste :novo")
        self.assertEqual(self.w.subtitle.text(), "novo")
        self.assertTrue(self.w.topic_btn.isHidden())
        self.receive(":srv MODE #Teste +h MeuNick", ":srv 331 MeuNick #Teste :No topic")
        self.assertFalse(self.w.topic_btn.isHidden())
        self.assertEqual(self.w.subtitle.text(), "Canal sem tópico")

    def test_highlights_word_boundaries_private_and_channel(self):
        self.assertTrue(mentions("Oi, [ABC]!", "{abc}"))
        self.assertFalse(mentions("meuNick-bot", "MeuNick"))
        self.w.open_conv(self.s, STATUS)
        self.receive(":Ana!u@h PRIVMSG #teste :MeuNick2", ":Ana!u@h PRIVMSG #teste :olá M\x02euNick!")
        self.assertTrue(self.c.item.font(0).bold())
        self.receive(":Ana!u@h PRIVMSG #Teste :mais", ":Ana!u@h PRIVMSG MeuNick :@meunick, oi")
        self.assertTrue(self.w.get_conv(self.s, "Ana").item.font(0).bold())
        self.w.open_conv(self.s, "#Teste")
        self.assertFalse(self.c.item.font(0).bold())
        self.assertEqual(self.w.chat.toPlainText().count("@ menção"), 1)
        self.receive(":Ana!u@h PRIVMSG #Teste :MeuNick?")
        self.assertEqual(self.w.chat.toPlainText().count("@ menção"), 2)
        self.assertFalse(self.c.item.font(0).bold())
        self.w.toggle_theme()
        self.assertEqual(self.w.chat.toPlainText().count("@ menção"), 2)

    def test_alerts_oper_and_tagmsg(self):
        status = self.w.get_conv(self.s, STATUS)
        count = len(status.rows)
        self.receive("@+typing=active :Ana!u@h TAGMSG #Teste")
        self.assertEqual(len(status.rows), count)
        self.assertNotIn("IRCop", self.actions(self.nick_menu()))
        self.receive(":srv 381 MeuNick :You are now an IRC operator",
                     ":srv NOTICE MeuNick :*** aviso", ":outro!u@h WALLOPS :teste")
        self.assertNotIn("IRCd", self.actions(self.nick_menu()))
        oper = self.actions(self.nick_menu())["IRCop"].menu()
        with patch.object(self.w, "show_oper") as show:
            self.actions(oper)["CHGHOST…"].trigger()
            show.assert_called_once_with(action="CHGHOST", nick="Ana")
        dialog = CommandDialog(self.w, self.s, "#Teste", "CHGHOST", "Ana")
        self.assertEqual(dialog.input.text(), "CHGHOST Ana <host>")
        self.assertFalse(dialog.confirm.isChecked())
        self.send.assert_not_called()
        self.receive(":MeuNick MODE MeuNick :-io")
        self.assertNotIn("IRCop", self.actions(self.nick_menu()))
        self.assertEqual(self.w.current[1], "#Teste")
        self.w.open_conv(self.s, ALERTS)
        for part in ("aviso", "381", "WALLOPS", "-io"):
            self.assertIn(part, self.w.chat.toPlainText())
        self.assertNotIn("TAGMSG", self.w.chat.toPlainText())
        self.assertNotIn(self.s.key(OPER_STATUS), self.s.convs)

    def test_user_modes_and_numeric_replies_never_pollute_ircop(self):
        self.receive(":MeuNick MODE MeuNick :+iwxz", ":srv 221 MeuNick +io",
                     ":srv 008 MeuNick +s :Server notice mask", ":srv 481 MeuNick :denied",
                     ":srv 491 MeuNick :no oper block", ":srv 464 MeuNick :bad password",
                     ":srv 501 MeuNick :unknown flag", ":srv 502 MeuNick :not yours",
                     ":srv MODE #Teste +o Ana", ":srv MODE Outra +i")
        self.assertTrue(self.s.oper)
        self.assertIn("srv aplicou o modo +o (op) em Ana", self.w.chat.toPlainText())
        self.assertFalse(self.w.get_conv(self.s, OPER_STATUS).rows)
        self.receive(":srv MODE MeuNick -o")
        self.assertFalse(self.s.oper)
        self.w.open_conv(self.s, ALERTS)
        text = self.w.chat.toPlainText()
        for item in ("MeuNick alterou os modos de MeuNick · +iwxz", "221", "008", "481", "491", "464", "501", "502",
                     "srv alterou os modos de Outra · +i", "srv alterou os modos de MeuNick · -o"):
            self.assertIn(item, text)
        self.assertNotIn("#Teste", text)
        self.assertNotIn(self.s.key(OPER_STATUS), self.s.convs)

    def test_server_snotices_and_operator_notices(self):
        self.receive(":srv 381 MeuNick :now oper")
        self.receive(":srv SNOTICE +c :entrada", ":srv NOTICE MeuNick :*** Notice -- aviso antigo",
                     ":srv NOTICE MeuNick :\x0302connect.LOCAL_CLIENT_CONNECT\x0f [info] evento",
                     "@draft/oper=admin :Ana!a@b NOTICE MeuNick :operadora",
                     ":srv NOTICE MeuNick :*** [Oper] aviso de operador",
                     "@unrealircd.org/json-log={} :srv NOTICE MeuNick :evento estruturado",
                     ":srv NOTICE MeuNick :notícia da rede",
                     "@+draft/oper :Bia!u@h NOTICE MeuNick :*** Notice -- imitação",
                     ":Bia!u@h NOTICE MeuNick :connect.LOCAL_CLIENT_CONNECT [info] falso",
                     "@draft/oper :Ana!a@b PRIVMSG MeuNick :conversa")
        self.w.open_conv(self.s, OPER_STATUS)
        text = self.w.chat.toPlainText()
        for part in ("entrada", "aviso antigo", "CONNECT [info] evento", "operadora",
                     "aviso de operador", "evento estruturado"):
            self.assertIn(part, text)
        for part in ("notícia", "imitação", "falso", "conversa"):
            self.assertNotIn(part, text)
        self.w.open_conv(self.s, ALERTS)
        self.assertIn("imitação", self.w.chat.toPlainText())
        self.assertIn("notícia", self.w.chat.toPlainText())
        self.assertTrue(self.s.oper)
        self.w.open_conv(self.s, "Ana")
        self.assertIn("conversa", self.w.chat.toPlainText())

    def test_ircop_tab_tracks_confirmed_privileges_only_on_its_own_network(self):
        key = self.s.key(OPER_STATUS)
        other = self.w.add_profile(Profile(name="Outra", nick="MeuNick"))
        self.w.on_status(other.profile.id, other.token, "online", True)
        self.receive(":srv MODE #Teste +o MeuNick", ":srv MODE MeuNick +iwxz",
                     ":srv SNOTICE +s :geral", "@draft/oper :Admin!u@h NOTICE MeuNick :oi")
        self.assertNotIn(key, self.s.convs)
        self.assertEqual(self.w.open_conv(self.s, OPER_STATUS).name, ALERTS)
        self.assertIn("geral", self.w.chat.toPlainText())
        self.receive(":srv MODE MeuNick +o", ":srv SNOTICE +s :administrativo")
        self.assertIn(key, self.s.convs)
        self.assertNotIn(key, other.convs)
        self.w.open_conv(self.s, OPER_STATUS)
        self.assertIn("administrativo", self.w.chat.toPlainText())
        self.receive(":srv 221 MeuNick +iwxz")
        self.assertNotIn(key, self.s.convs)
        self.assertEqual(self.w.current[1], ALERTS)
        self.assertNotIn("administrativo", self.w.chat.toPlainText())
        self.receive(":srv 381 MeuNick :now oper")
        self.assertFalse(self.s.convs[key].rows)
        self.w.on_status(self.s.profile.id, self.s.token, "offline", False)
        self.assertNotIn(key, self.s.convs)
        self.assertTrue(self.w.oper_action.isEnabled())

    def test_ctcp_wire_and_reply(self):
        ctcp = self.actions(self.nick_menu())["CTCP"].menu()
        with patch("nexusirc.protocol.time.time_ns", return_value=1700000000000000000):
            self.actions(ctcp)["PING"].trigger()
        self.send.assert_called_once_with("PRIVMSG Ana :\x01PING 1700000000000\x01")
        with patch("nexusirc.protocol.time.time_ns", return_value=1700000000123000000):
            self.receive(":Ana!a@b NOTICE MeuNick :\x01PING 1700000000000\x01")
        self.assertIn("123 ms", self.w.chat.toPlainText())
        self.submit("/ctcp Ana time")
        self.send.assert_called_with("PRIVMSG Ana :\x01TIME\x01")
        self.receive(":Ana!a@b NOTICE MeuNick :\x01VERSION Cliente 1.0\x01")
        self.assertIn("Cliente 1.0", self.w.chat.toPlainText())
        self.assertEqual(command_line("/ctcp Ana version")[0], "PRIVMSG Ana :\x01VERSION\x01")
        self.assertFalse(self.s.logs)

    def test_part_closes_and_logs_remain_after_late_replies(self):
        self.receive(":Ana!a@b PRIVMSG #Teste :antes de sair")
        self.submit("/part")
        self.send.assert_called_with("PART #Teste")
        self.receive(":MeuNick!a@b PART #teste :até", ":srv 332 MeuNick #Teste :tarde",
                     ":srv 353 MeuNick = #Teste :Ana", ":srv 366 MeuNick #Teste :done")
        self.assertNotIn("#teste", self.s.convs)
        self.assertNotEqual(self.w.current[1], "#Teste")
        self.assertEqual(self.s.groups[CHANNELS].childCount(), 0)
        self.assertEqual(self.s.groups[GENERAL].childCount(), 1)
        logs = LogsDialog(self.w)
        self.assertEqual(logs.table.item(0, 3).text(), "antes de sair")
        self.assertFalse((self.folder / "history.sqlite3").exists())
        self.receive(":MeuNick!a@b JOIN #Teste", ":Ana!a@b KICK #Teste MeuNick :motivo")
        self.assertNotIn("#teste", self.s.convs)
        self.assertIn(self.s.key(ALERTS), self.s.convs)

    def test_log_search_pagination_network_privacy_and_old_stamps(self):
        self.s.profile.history = True
        for i in range(102):
            self.w.history.add(self.s.profile.id, "#teste", "10:30", "Ana", f"linha {i}")
        self.w.history.add("outro", "#teste", "11:00", "Ana", "outra rede")
        self.receive(":Ana!u@h PRIVMSG MeuNick :\x0304Ação 100% concluída",
                     ":NickServ!s@h PRIVMSG MeuNick :mensagem reservada",
                     ":srv NOTICE MeuNick :aviso reservado")
        self.submit("/w Ana")
        self.receive(":srv 311 MeuNick Ana ident host * :segredo", ":srv 318 MeuNick Ana :done")
        logs = LogsDialog(self.w)
        self.assertEqual(logs.table.rowCount(), 100)
        logs.next.click()
        self.assertEqual(logs.table.rowCount(), 3)
        self.assertEqual(logs.table.item(2, 0).text(), "10:30")
        logs.query.setText("AÇÃO 100%")
        logs.search.click()
        self.assertEqual(logs.table.rowCount(), 1)
        self.assertEqual(logs.table.item(0, 3).text(), "Ação 100% concluída")
        logs.target.setCurrentIndex(logs.target.findData("#teste"))
        self.assertEqual(logs.table.rowCount(), 0)
        logs.query.setText("Ana")
        logs.search.click()
        self.assertEqual(logs.table.rowCount(), 100)
        self.assertEqual(logs.target.count(), 3)

    def test_alias_editor_formatting_expansion_and_storage(self):
        dialog = AliasDialog(self.w, self.s.profile)
        dialog.name.setText("/rir1")
        dialog.text.setText(r"/me \x0304ri com $1- em $chan\x0f")
        self.assertIn("color:", dialog.preview.text())
        dialog.save()
        self.s.profile.aliases = dialog.aliases
        self.w.persist()
        self.assertEqual(load_profiles()[0].aliases, dialog.aliases)
        self.submit("/RIR1 Ana e Bia")
        self.send.assert_called_once_with("PRIVMSG #Teste :\x01ACTION \x0304ri com Ana e Bia em #Teste\x0f\x01")
        self.assertIn("ri com Ana e Bia em #Teste", self.w.chat.toPlainText())
        self.assertEqual(expand_alias("/x um dois", {"x": "$me $2 $1"}, "eu", "#lab"), "eu dois um")
        for name in ("abc d", "/whois", "/cs", "/ChanServ"):
            with self.assertRaises(ValueError):
                validate_alias(name, "oi", self.s.profile.services)
        with self.assertRaises(ValueError):
            validate_alias("a", "texto\noutro", self.s.profile.services)

    def test_alias_editor_new_edit_remove_and_text_decoration(self):
        self.s.profile.aliases = {"rir": "haha", "ola": "Olá!"}
        dialog = AliasDialog(self.w, self.s.profile)
        dialog.listing.setCurrentRow(1)
        self.assertEqual(dialog.name.text(), "/rir")
        dialog.remove()
        self.assertNotIn("rir", dialog.aliases)
        dialog.listing.setCurrentRow(0)
        self.assertEqual(dialog.name.text(), "/ola")
        dialog.text.clear()
        dialog.insert("02")
        dialog.text.insert("Olá!")
        self.assertIn("font-weight:bold", dialog.preview.text())
        dialog.save()
        self.assertEqual(expand_alias("/ola", dialog.aliases, "eu", "#teste"), "\x02Olá!")
        self.assertEqual(self.s.profile.aliases["rir"], "haha")

    def test_leave_using_tree_and_suppress_pending_topic(self):
        class LeaveMenu(QMenu):
            def exec(self, pos):
                next(a for a in self.actions() if a.text() == "Sair do canal").trigger()
        with patch("nexusirc.app.QMenu", LeaveMenu):
            self.w.tree_menu(self.w.tree.visualItemRect(self.c.item).center())
        self.send.assert_called_once_with("PART #Teste")
        self.w.open_conv(self.s, "Ana")
        self.receive(":MeuNick!a@b PART #Teste")
        self.assertEqual(self.w.current[1], "Ana")
        self.w.request_channel_info(self.s, self.c, "TOPIC")
        self.assertNotIn("#teste", self.s.convs)
        self.assertEqual(self.send.call_count, 1)

    def test_network_logs_are_isolated(self):
        self.receive(":Ana!a@b PRIVMSG #Teste :mensagem da primeira rede")
        other = self.w.add_profile(Profile(name="Outro"))
        self.w.add_row(other, "#Teste", "Ana", "mensagem da segunda rede", save=True)
        logs = LogsDialog(self.w)
        self.assertEqual(logs.table.rowCount(), 1)
        self.assertIn("primeira rede", logs.table.item(0, 3).text())
        logs.network.setCurrentIndex(1)
        self.assertEqual(logs.table.rowCount(), 1)
        self.assertIn("segunda rede", logs.table.item(0, 3).text())

    def test_service_replies_separate_from_alerts_and_operators(self):
        self.s.profile.services["ns"] = "Contas"
        self.receive(":Global!services@host NOTICE MeuNick :Aviso de manutenção",
                     ":OperServ!services@host NOTICE MeuNick :Aviso de operadores",
                     ":contas!services@host PRIVMSG MeuNick :Identificado",
                     ":ChanServ!services@host NOTICE MeuNick :Acesso negado")
        for name, text in (("Global", "manutenção"), ("OperServ", "operadores"),
                           ("ChanServ", "Acesso negado"), ("Contas", "Identificado")):
            conv = self.w.open_conv(self.s, name)
            self.assertIs(conv.item.parent(), self.s.groups[BOTS])
            self.assertIn(text, self.w.chat.toPlainText())
        self.assertFalse(self.w.get_conv(self.s, ALERTS).rows)
        self.assertNotIn(self.s.key(OPER_STATUS), self.s.convs)
        self.assertEqual(self.w.badge_count, 0)
        self.assertFalse(self.s.logs)

    def test_groups_per_network_and_collapsed_unread_counts(self):
        self.assertEqual(list(self.s.groups), [GENERAL, BOTS, CHANNELS, PRIVATE])
        icons = [group.icon(0).cacheKey() for group in self.s.groups.values()]
        self.assertEqual(len(set(icons)), 4)
        self.assertNotIn(0, icons)
        self.assertIs(self.c.item.parent(), self.s.groups[CHANNELS])
        self.assertIs(self.w.get_conv(self.s, ALERTS).item.parent(), self.s.groups[GENERAL])
        self.receive(":Ana!u@h PRIVMSG MeuNick :oi")
        group = self.s.groups[PRIVATE]
        tree = self.w.tree
        pos = tree.visualItemRect(group).center()
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        self.assertFalse(group.isExpanded())
        self.assertEqual(self.w.current[1], "#Teste")
        self.receive(":Bia!u@h PRIVMSG MeuNick :boa tarde")
        self.assertEqual(group.text(0), "Privados  (2)")
        self.assertFalse(group.isExpanded())
        with patch("nexusirc.app.QMenu") as menu:
            self.w.tree_menu(pos)
            menu.assert_not_called()
        self.w.remove_conversation(self.s, "Bia")
        self.assertEqual(group.text(0), "Privados  (1)")
        self.w.open_conv(self.s, "Ana")
        self.assertTrue(group.isExpanded())
        self.assertEqual(group.text(0), "Privados")
        self.assertEqual(self.w.badge_count, 0)
        self.submit("/whois Ana")
        self.assertIs(tree.currentItem().parent(), group)
        other = self.w.add_profile(Profile(name="Outra"))
        self.w.open_conv(other, "Ana")
        self.assertIsNot(other.groups[PRIVATE], group)
        self.assertIs(tree.currentItem().parent(), other.groups[PRIVATE])
        self.w.toggle_theme()
        for key, section in zip(icons, self.s.groups.values()):
            self.assertNotEqual(section.icon(0).cacheKey(), key)

    def test_group_updates_when_the_network_settings_change(self):
        conv = self.w.open_conv(self.s, "MeuBot")
        self.assertIs(conv.item.parent(), self.s.groups[PRIVATE])
        self.s.profile.services["ns"] = "MeuBot"
        self.w.regroup(self.s)
        self.assertIs(conv.item.parent(), self.s.groups[BOTS])
        self.assertIs(self.w.tree.currentItem(), conv.item)
        self.assertEqual(self.w.current[1], "MeuBot")
        room = self.w.open_conv(self.s, "$sala")
        self.receive(":srv 005 MeuNick CHANTYPES=#$ :supported")
        self.assertIs(room.item.parent(), self.s.groups[CHANNELS])
        self.assertIs(self.w.tree.currentItem(), room.item)

    def test_away_back_only_for_joined_channels_and_after_confirmation(self):
        self.receive(":MeuNick!a@b JOIN #Outro")
        self.w.open_conv(self.s, "#SomenteJanela")
        self.w.open_conv(self.s, "Ana")
        self.send.reset_mock()
        with patch("nexusirc.app.QTimer.singleShot") as timer:
            self.submit("/away fui almoçar")
            self.send.assert_called_once_with("AWAY :fui almoçar")
            self.receive(":Ana!a@b AWAY :outro", ":srv 306 MeuNick :now away")
            self.assertEqual(self.s.away, "fui almoçar")
            self.assertEqual(self.w.away_btn.text(), "Voltar")
            self.assertIn("Ausente", self.w.statusBar().currentMessage())
            timer.call_args.args[-1]()
            self.receive(":srv 306 MeuNick :duplicado")
            self.assertEqual(self.send.call_args_list[1:], [
                call("PRIVMSG #Teste :\x01ACTION está ausente · fui almoçar\x01"),
                call("PRIVMSG #Outro :\x01ACTION está ausente · fui almoçar\x01")])
            self.assertEqual(self.w.current[1], "Ana")
            self.submit("/back")
            self.send.assert_called_with("AWAY")
            self.receive(":srv 305 MeuNick :back")
            timer.call_args.args[-1]()
            self.assertEqual(self.send.call_args_list[-2:], [
                call("PRIVMSG #Teste :\x01ACTION está de volta!\x01"),
                call("PRIVMSG #Outro :\x01ACTION está de volta!\x01")])
            self.assertFalse(self.s.away)
            self.assertEqual(self.w.away_btn.text(), "Away")
            self.assertFalse(self.c.unread)

    def test_away_button_and_prompt(self):
        self.assertEqual(self.w.away_btn.text(), "Away")
        with patch("nexusirc.app.QInputDialog.getText", return_value=("almoço", True)) as prompt:
            self.w.away_btn.click()
        self.assertEqual(prompt.call_args.args[1], "Away")
        self.send.assert_called_once_with("AWAY :almoço")
        self.receive(":srv 306 MeuNick :away")
        self.assertEqual(self.w.away_btn.text(), "Voltar")
        self.w.away_btn.click()
        self.send.assert_called_with("AWAY")
        self.receive(":srv 305 MeuNick :back")
        self.assertEqual(self.w.away_btn.text(), "Away")

    def test_away_no_announcement_after_part_error_or_disconnect(self):
        self.receive(":MeuNick!a@b JOIN #Outro")
        self.send.reset_mock()
        with patch("nexusirc.app.QTimer.singleShot") as timer:
            self.submit("/away")
            self.receive(":srv 263 MeuNick AWAY :try later")
            self.assertIsNone(self.s.away_pending)
            self.send.assert_called_once_with("AWAY :Ausente")
            self.submit("/away")
            self.receive(":srv 306 MeuNick :now away")
            send_next = timer.call_args.args[-1]
            self.receive(":MeuNick!a@b PART #Outro :fim")
            send_next()
            self.assertEqual(self.send.call_count, 3)
            self.w.on_status(self.s.profile.id, self.s.token, "offline", False)
            self.assertFalse(self.s.away)
            self.assertIsNone(self.s.announcement)

    def test_private_badge_across_networks_and_minimized(self):
        self.w.open_conv(self.s, STATUS)
        self.receive(":Ana!a@b PRIVMSG MeuNick :boa tarde",
                     ":Ana!a@b PRIVMSG #Teste :MeuNick, tudo bem?")
        self.assertEqual(self.w.badge_count, 2)
        self.assertTrue(self.w.get_conv(self.s, "Ana").item.font(0).bold())
        self.assertTrue(self.c.item.font(0).bold())
        self.w.open_conv(self.s, "Ana")
        self.assertEqual(self.w.badge_count, 1)
        self.assertNotIn("@ menção", self.w.chat.toPlainText())
        self.w.showMinimized()
        self.receive(":Ana!a@b PRIVMSG MeuNick :outra")
        self.assertEqual(self.w.badge_count, 2)
        other = self.w.add_profile(Profile(name="Externa", nick="eu"))
        self.w.on_message(other.profile.id, other.token, parse(":Bia!u@h PRIVMSG eu :oi"))
        self.assertEqual(self.w.badge_count, 3)
        self.w.showNormal()
        self.w.activateWindow()
        self.app.processEvents()
        self.w.mark_read()
        self.assertEqual(self.w.badge_count, 2)
        self.w.open_conv(self.s, "#Teste")
        self.assertEqual(self.w.badge_count, 1)
        self.w.remove_conversation(other, "Bia")
        self.assertEqual(self.w.badge_count, 0)

    def test_toolbar_icons_and_labels_fit_at_minimum_width(self):
        self.w.open_conv(self.s, STATUS)
        self.w.resize(self.w.minimumSize())
        self.addCleanup(self.app.setStyleSheet, DARK)
        for dark in (True, False):
            if not dark:
                self.w.toggle_theme()
            for online in (False, True):
                self.s.ready = online
                self.s.away = "almoço" if online else ""
                self.w.refresh_controls()
                self.app.processEvents()
                connection = self.w.disconnect_btn if online else self.w.connect_btn
                for button in (self.w.new_btn, connection, self.w.settings.parent()):
                    self.assertTrue(button.isVisible())
                    self.assertFalse(button.icon().isNull())
                    self.assertGreaterEqual(button.width(), button.sizeHint().width(), button.text())
            dialog = CredentialsDialog(self.w, self.s.profile, True)
            connect = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
            self.assertEqual(connect.text(), "Conectar")
            self.assertFalse(connect.icon().isNull())
            dialog.close()

    def test_settings_and_network_menu_icon_insets(self):
        self.addCleanup(self.app.setStyleSheet, DARK)
        captured = []
        class CaptureMenu(QMenu):
            def exec(self, pos):
                captured.append(self)

        for dark in (True, False):
            if not dark:
                self.w.toggle_theme()
            with patch("nexusirc.app.QMenu", CaptureMenu):
                self.w.tree_menu(self.w.tree.visualItemRect(self.s.item).center())
            self.w.settings.aboutToShow.emit()
            for menu in (self.w.settings, captured.pop()):
                menu.adjustSize()
                action = menu.actions()[0]
                rect = menu.actionGeometry(action)
                self.assertGreaterEqual(rect.left(), 4)
                self.assertFalse(action.icon().isNull())
                # Measure the painted icon independently of the theme's colors.
                image = menu.grab(rect).toImage()
                scale = image.devicePixelRatio()
                background = image.pixel(0, image.height() // 2)
                ink = [x for x in range(round(28 * scale))
                       if any(image.pixel(x, y) != background for y in range(image.height()))]
                self.assertTrue(ink)
                self.assertGreaterEqual(min(ink), 7 * scale)

    def test_context_menus_and_open_pvt(self):
        menus = []
        class TestMenu(QMenu):
            def exec(self, pos):
                menus.append({a.text(): not a.icon().isNull() for a in self.actions()})
        self.assertEqual(self.w.query_btn.text(), "Abrir PVT")
        with patch("nexusirc.app.QInputDialog.getText", return_value=("@Ana", True)):
            self.w.query_btn.click()
        self.assertEqual(self.w.current[1], "Ana")
        self.assertTrue(self.w.disconnect_btn.isHidden())
        self.send.assert_not_called()
        private = self.w.get_conv(self.s, "Ana")
        with patch("nexusirc.app.QMenu", TestMenu):
            for item in (self.s.item, self.c.item, private.item):
                self.app.processEvents()
                self.w.tree_menu(self.w.tree.visualItemRect(item).center())
        self.assertTrue(menus[0]["Desconectar"])
        self.assertTrue(menus[0]["Remover rede…"])
        self.assertNotIn("Conectar com senha…", menus[0])
        self.assertTrue(menus[1]["Sair do canal"])
        self.assertTrue(menus[2]["Fechar conversa"])
        for menu in menus[1:]:
            for action in ("Desconectar", "Conectar", "Editar perfil…", "Remover rede…"):
                self.assertNotIn(action, menu)

    def test_ctrl_k_topic_chat_and_logs(self):
        from nexusirc.richtext import TopicDialog
        from nexusirc.formatting import render, PALETTE
        self.assertEqual(len(PALETTE), 99)
        self.assertEqual(PALETTE[16], "#470000")
        self.assertEqual(PALETTE[98], "#ffffff")
        rendered = render("\x0304,02A\x0316B\x0399C\x03D")
        self.assertIn("color:" + readable_color("#470000", "#00007f") + ";background-color:#00007f", rendered)
        self.assertEqual(rendered.count("background-color:#00007f"), 3)
        self.assertIn("color:#aabbcc", render("\x04aabbcc,123456X\x0f"))
        self.receive(":srv 332 MeuNick #Teste :\x0304,02Meu tópico\x0f")
        self.assertIn("background-color:#00007f", self.w.subtitle.text())
        self.assertEqual(self.c.topic, "\x0304,02Meu tópico\x0f")
        self.w.toggle_theme()
        self.assertIn(readable_color("#ff0000", "#00007f"), self.w.subtitle.text())
        dialog = TopicDialog(self.w, self.c.name, self.c.topic)
        self.assertEqual(dialog.input.text(), self.c.topic)
        self.assertIn(readable_color("#ff0000", "#00007f"), dialog.preview.text())
        QTest.keyClick(self.w.entry, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClicks(self.w.entry, "16texto")
        self.assertIn("#470000", self.w.preview.text())
        self.w.submit()
        self.assertTrue(self.w.preview.isHidden())
        self.send.assert_called_with("PRIVMSG #Teste :\x0316texto")
        self.assertIn("#470000", self.w.chat.toHtml())
        logs = LogsDialog(self.w)
        self.assertIn("#470000", logs.table.cellWidget(0, 3).text())
        self.assertEqual(logs.table.item(0, 3).text(), "texto")
        self.assertIn("Gravação desativada", logs.info.text())

    def test_contrast_across_chat_highlights_logs_and_previews(self):
        from nexusirc.richtext import TopicDialog
        self.receive(":srv NOTICE MeuNick :[Logon News] \x0302Virtualife\x0f",
                     ":srv 332 MeuNick #Teste :\x0302Assunto",
                     ":Ana!a@b PRIVMSG #Teste :\x0302MeuNick, bom dia!")
        self.assertIn(readable_color("#00007f", "#181f2d"), self.w.subtitle.text())
        self.assertIn(readable_color("#00007f", "#453822"), self.w.chat.toHtml())
        self.assertEqual(self.s.logs[-1][-1], "\x0302MeuNick, bom dia!")
        logs = LogsDialog(self.w)
        self.assertIn(readable_color("#00007f", "#131824"), logs.table.cellWidget(0, 3).text())
        self.w.open_conv(self.s, ALERTS)
        self.assertIn(readable_color("#00007f", "#101520"), self.w.chat.toHtml())
        self.w.toggle_theme()
        self.assertIn("#00007f", self.w.chat.toHtml())
        self.w.open_conv(self.s, "#Teste")
        self.assertIn("#00007f", self.w.subtitle.text())
        self.assertEqual(self.c.topic, "\x0302Assunto")
        aliases = AliasDialog(self.w, self.s.profile)
        aliases.text.setText(r"\x0300teste")
        topic = TopicDialog(self.w, "#Teste", "\x0300tema")
        self.w.entry.setText("\x0300oi")
        for label in (aliases.preview, topic.preview, self.w.preview):
            self.assertIn(readable_color("#ffffff", "#f4f6fa"), label.text())
        self.w.submit()
        self.send.assert_called_with("PRIVMSG #Teste :\x0300oi")

    def test_format_button_combines_styles_on_selected_text_and_sends_raw_codes(self):
        entry = self.w.entry
        self.assertTrue(self.w.format_btn.isEnabled())
        menu = self.w.format_btn.menu()
        actions = {a.text().split("\t")[0]: a for a in menu.actions()}
        entry.setText("🙂 olá mundo")
        entry.setSelection(3, 3)
        for label in ("Negrito", "Sublinhado", "Itálico"):
            actions[label].trigger()
            self.assertEqual(entry.selectedText(), "olá")
        actions["Cor do texto"].menu().actions()[2].trigger()
        actions["Cor de fundo"].menu().actions()[8].trigger()
        self.assertEqual(clean_text(entry.text()), "🙂 olá mundo")
        self.assertIn("\x0302,08olá", entry.text())
        self.assertEqual(entry.text().count("\x03"), 2)
        for style in ("font-weight:bold", "text-decoration:underline", "font-style:italic",
                      "color:#00007f", "background-color:#ffff00"):
            self.assertIn(style, self.w.preview.text())
        self.assertTrue(self.w.preview.text().endswith("</span> mundo"))
        raw = entry.text()
        self.w.submit()
        self.send.assert_called_once_with("PRIVMSG #Teste :" + raw)
        self.assertIn("🙂 olá mundo", self.w.chat.toPlainText())
        self.assertEqual(self.s.logs[-1][-1], raw)
        self.w.on_status(self.s.profile.id, self.s.token, "offline", False)
        self.assertFalse(self.w.format_btn.isEnabled())

    def test_format_before_typing_clear_and_keyboard_selection(self):
        entry = self.w.entry
        menu = self.w.format_btn.menu()
        actions = {a.text().split("\t")[0]: a for a in menu.actions()}
        actions["Negrito"].trigger()
        QTest.keyClicks(entry, "abc")
        actions["Texto normal"].trigger()
        QTest.keyClicks(entry, " def")
        self.assertEqual(entry.text(), "\x02abc\x0f def")
        entry.setSelection(2, 1)
        actions["Limpar formatação"].trigger()
        self.assertEqual(entry.text(), "\x02a\x0fb\x02c\x0f def")
        actions["Limpar formatação"].trigger()
        self.assertEqual(entry.text(), "abc def")
        entry.setSelection(4, 3)
        QTest.keyClick(entry, Qt.Key.Key_U, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(entry, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(entry.text(), "abc \x1f\x02def\x02\x1f")
        entry.insert_color(2)
        self.assertEqual(entry.selectedText(), "def")
        QTest.keyClick(entry, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(entry.text(), "abc def")
        self.assertTrue(self.w.preview.isHidden())
        for label, code in (("Tachado", "\x1e"), ("Monoespaçado", "\x11"), ("Inverter cores", "\x16")):
            entry.setText("abc")
            entry.selectAll()
            actions[label].trigger()
            self.assertEqual(entry.text(), code + "abc" + code)

    def test_color_selection_preserves_numeric_neighbors_and_existing_color(self):
        entry = self.w.entry
        entry.setText("item,123")
        entry.setSelection(4, 2)
        entry.insert_color(5)
        self.assertEqual(clean_text(entry.text()), "item,123")
        entry.setText("\x0304abcde")
        entry.setSelection(4, 3)
        entry.insert_color(2, background=True)
        self.assertEqual(entry.text(), "\x0304a\x0304,02bcd\x0304,99e")
        entry.clear()
        entry.insert_color(2)
        entry.insert_color(8, background=True)
        entry.insert("abc")
        self.assertEqual(entry.text(), "\x0302,08abc")

    def test_ctrl_k_palette_applies_to_selected_words(self):
        entry = self.w.entry
        entry.setFocus()
        entry.setText("bom dia")
        entry.setSelection(4, 3)
        QTest.keyClick(entry, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
        palette = self.app.activePopupWidget()
        self.assertIsInstance(palette, QMenu)
        self.addCleanup(palette.hide)
        position = palette.actionGeometry(palette.actions()[7]).center()
        QTest.mouseClick(palette, Qt.MouseButton.LeftButton, pos=position)
        self.assertEqual(entry.text(), "bom \x0307dia\x03")
        self.assertEqual(entry.selectedText(), "dia")

    def test_oper_settings_offline_per_profile_and_masked_credentials(self):
        from nexusirc.auth import OperSettings
        from PySide6.QtWidgets import QLineEdit
        other = self.w.add_profile(Profile(name="Outra", host="outra.local"))
        self.w.profiles.append(other.profile)
        self.w.on_status(self.s.profile.id, self.s.token, "offline", False)
        self.assertTrue(self.w.oper_action.isEnabled())
        with patch("nexusirc.app.OperSettings") as settings:
            self.w.oper_action.trigger()
            settings.assert_called_once_with(self.w, self.s)
        dialog = OperSettings(self.w, self.s)
        self.assertFalse(dialog.login.isEnabled())
        dialog.network.setCurrentIndex(1)
        dialog.user.setText("administrador")
        dialog.password.setText("senha-de-teste")
        self.assertEqual(dialog.password.echoMode(), QLineEdit.EchoMode.Password)
        dialog.auto.setChecked(True)
        with patch("nexusirc.auth.secret") as vault:
            dialog.store()
            vault.assert_called_once_with(other.profile, "oper", "senha-de-teste", user="administrador")
        saved = load_profiles()
        self.assertFalse(saved[0].oper_user)
        self.assertEqual(saved[1].oper_user, "administrador")
        self.assertTrue(saved[1].auto_oper)
        self.assertNotIn("senha-de-teste", (self.folder / "profiles.json").read_text())
        self.send.assert_not_called()

    def test_oper_now_is_manual_and_does_not_grant_status(self):
        from nexusirc.auth import OperSettings
        dialog = OperSettings(self.w, self.s)
        self.assertTrue(dialog.login.isEnabled())
        dialog.user.setText("lab")
        dialog.password.setText("exemplo")
        dialog.login.click()
        self.send.assert_called_once_with("OPER lab exemplo")
        self.assertFalse(self.s.oper)
        self.assertEqual(self.w.current[1], ALERTS)
        self.assertNotIn("exemplo", self.w.chat.toPlainText())
        self.assertFalse(self.s.logs)
        self.receive(":srv 381 MeuNick :now oper")
        self.assertTrue(self.s.oper)

    def test_nickserv_secret_scoped_and_never_in_profiles(self):
        from nexusirc.app import ProfileDialog
        from nexusirc.auth import secret_id
        from PySide6.QtWidgets import QLineEdit
        dialog = ProfileDialog(self.w, self.s.profile)
        self.assertEqual(dialog.nick_password.echoMode(), QLineEdit.EchoMode.Password)
        dialog.nick_password.setText("nick-secreto")
        with patch("nexusirc.app.secret") as vault:
            dialog.validate()
        p = dialog.result_profile
        self.assertTrue(p.identify_nick)
        vault.assert_called_once_with(p, "nick", "nick-secreto")
        self.assertNotEqual(secret_id(p, "nick"), secret_id(replace(p, host="outro"), "nick"))
        self.assertNotEqual(secret_id(p, "nick"), secret_id(replace(p, nick="Outro"), "nick"))
        self.w.profiles = [p]
        self.w.persist()
        self.assertNotIn("nick-secreto", (self.folder / "profiles.json").read_text())
        self.s.profile = p
        with patch("nexusirc.app.secret", return_value="nick-secreto"), patch("nexusirc.app.IRCConnection") as conn:
            self.w.start(self.s, "", "")
            self.assertEqual(conn.call_args.kwargs["nick_password"], "nick-secreto")
            self.assertEqual(conn.call_args.kwargs["oper_password"], "")
        remove = ProfileDialog(self.w, p)
        remove.forget_nick.setChecked(True)
        with patch("nexusirc.app.secret") as vault:
            remove.validate()
            vault.assert_called_once_with(p, "nick", "")
        self.assertFalse(remove.result_profile.identify_nick)

    def test_nickserv_requires_tls(self):
        from nexusirc.app import ProfileDialog
        dialog = ProfileDialog(self.w, self.s.profile)
        dialog.nick_password.setText("senha")
        dialog.tls.setChecked(False)
        with patch("nexusirc.app.secret") as vault, patch("nexusirc.app.QMessageBox.warning"):
            dialog.validate()
        self.assertIsNone(dialog.result_profile)
        vault.assert_not_called()
