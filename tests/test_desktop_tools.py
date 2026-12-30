"""Offline regression tests for first launch, privacy and channel controls."""
from dataclasses import replace
import json
import os
from pathlib import Path
from queue import Queue
import tempfile
import unittest
from unittest.mock import Mock, patch, call

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox
from nexusirc import __version__, config
from nexusirc.app import MainWindow, ProfileDialog, STATUS, ALERTS
from nexusirc.channel import can_manage_bans
from nexusirc.config import Profile, load_profiles, save_profiles, export_profiles
from nexusirc.network import certificate_for
from nexusirc.protocol import DEFAULT_QUIT, PREVIOUS_QUIT, clean_text, pack, parse
from nexusirc.sharing import client_message, cpu_details, system_message, uptime
from nexusirc.tools import NetworkList, MentionsDialog, BansDialog, alert_allowed


class DesktopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in ("ROOT", "DATA"):
            p = patch.object(config, name, self.root)
            p.start()
            self.addCleanup(p.stop)
        self.w = MainWindow()
        self.addCleanup(self.w.close)

    def session(self):
        self.p = Profile(name="Local", nick="Eu", host="irc.example.org")
        self.w.profiles.append(self.p)
        self.s = self.w.add_profile(self.p)
        self.w.open_conv(self.s, STATUS)
        self.s.client = Mock(thread=None)
        self.s.client.stop_event.is_set.return_value = False
        self.s.token = object()
        self.w.on_status(self.p.id, self.s.token, "Online", True)
        self.receive(":Eu!u@h JOIN #Teste", ":Ana!a@b JOIN #Teste")
        self.c = self.w.get_conv(self.s, "#Teste")
        self.sent = self.s.client.send
        self.sent.reset_mock()

    def receive(self, *lines):
        for line in lines:
            self.w.on_message(self.p.id, self.s.token, parse(line))

    def test_fresh_install_defaults_only_once(self):
        with patch.object(self.w, "start") as start:
            self.w.setup_first_run()
            profile = load_profiles()[0]
            self.assertEqual((profile.name, profile.host, profile.port, profile.tls, profile.channels),
                             ("Virtualife", "overlord.virtualife.com.br", 6697, True, "#nexusirc"))
            self.assertRegex(profile.nick, r"^Nexus[0-9a-f]{4}$")
            start.assert_called_once_with(self.w.sessions[profile.id], "", "")
            self.assertIsNone(config.first_profile())
            save_profiles([])
            self.assertIsNone(config.first_profile())
            self.assertEqual(load_profiles(), [])
            (self.root / "profiles.json").write_text("broken")
            self.assertIsNone(config.first_profile())
            self.assertEqual((self.root / "profiles.json").read_text(), "broken")

    def test_startup_obeys_each_profile(self):
        self.session()
        editor = ProfileDialog(self.w, self.p)
        editor.auto_connect.setChecked(True)
        editor.validate()
        extra = replace(self.p, id="other", auto_connect=True, channels="#other")
        self.w.profiles.append(extra)
        other = self.w.add_profile(extra)
        self.assertTrue(editor.result_profile.auto_connect)
        with patch.object(self.w, "connect_session") as connect:
            self.w.setup_first_run()
            connect.assert_called_once_with(other)

    def test_quit_migrates_only_old_default_and_preserves_custom(self):
        save_profiles([Profile(quit_message=PREVIOUS_QUIT), Profile(quit_message="Meu QUIT")])
        self.assertEqual([p.quit_message for p in load_profiles()], [DEFAULT_QUIT, "Meu QUIT"])
        self.assertIn("\x02Nexus\x02IRC |", DEFAULT_QUIT)
        self.assertEqual(clean_text(DEFAULT_QUIT).strip(),
                         "NexusIRC | Open Source IRC Client for Linux | Built with Python | "
                         "https://nexusirc.gsehnen.com.br | https://github.com/gsehnen/NexusIRC")
        self.assertLessEqual(len(pack("QUIT :" + DEFAULT_QUIT)), 512)

    def test_certificate_confirmation_scope_and_forget(self):
        self.session()
        decision = Queue()
        pem = "-----BEGIN CERTIFICATE-----\nY2VydA==\n-----END CERTIFICATE-----"
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as ask:
            self.w.confirm_certificate(self.p.id, object(), pem, decision)
            self.assertFalse(decision.get_nowait())
            ask.assert_not_called()
            self.w.confirm_certificate(self.p.id, self.s.token, pem, decision)
            self.assertTrue(decision.get_nowait())
            self.assertIn("SHA-256", ask.call_args.args[2])
            self.assertEqual(ask.call_args.args[-1], QMessageBox.StandardButton.No)
        self.assertEqual(load_profiles()[0].trusted_certificate, certificate_for(self.p, pem))
        for case in ("host", "port", "forget"):
            editor = ProfileDialog(self.w, self.p)
            if case == "host":
                editor.fields["host"].setText("new.example.org")
            elif case == "port":
                editor.port.setValue(443)
            else:
                editor.forget_certificate.setChecked(True)
            editor.validate()
            self.assertFalse(editor.result_profile.trusted_certificate)

    @patch("nexusirc.sharing.uptime", return_value="Ligado há 1h 2min")
    def test_share_in_channel_and_private_with_consent(self, _uptime):
        self.session()
        self.w.entry.setText("rascunho")
        self.assertFalse(self.w.can_share(self.s, STATUS))
        self.assertFalse(self.w.can_share(self.s, ALERTS))
        self.assertFalse(self.w.can_share(self.s, "NickServ"))
        self.assertFalse(self.w.can_share(self.s, "Ana,Bia"))
        self.assertIn(__version__, client_message())
        self.w.open_conv(self.s, "Ana")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as confirm:
            self.w.share(self.s, "Ana", system_message())
            self.assertIn("Ligado há 1h 2min", confirm.call_args.args[2])
            self.assertEqual(confirm.call_args.args[-1], QMessageBox.StandardButton.No)
            self.sent.assert_not_called()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            for name in ("#Teste", "Ana"):
                menu = QMenu(self.w)
                self.w.share_actions(menu, self.s, name)
                actions = {a.text(): a for a in menu.actions()}
                actions["Oferecer NexusIRC…"].trigger()
                self.sent.assert_called_with(f"PRIVMSG {name} :{client_message()}")
                actions["Informações da máquina…"].trigger()
                self.sent.assert_called_with(f"PRIVMSG {name} :{system_message()}")
        self.assertEqual(self.w.entry.text(), "")
        self.w.open_conv(self.s, "#Teste")
        self.assertEqual(self.w.entry.text(), "rascunho")
        self.c.leave()
        self.assertFalse(self.w.can_share(self.s, "#Teste"))

    def test_system_information_contains_only_requested_fields(self):
        info = "\n\n".join(f"processor : {n}\nphysical id : 0\ncore id : {n // 2}\n"
                           "model name : Example CPU 4000\nSerial : never-send-this" for n in range(4))
        with patch("platform.freedesktop_os_release", return_value={"NAME": "Ubuntu", "VERSION_ID": "24.04"}), \
                patch("platform.machine", return_value="x86_64"), patch("os.cpu_count", return_value=4), \
                patch("platform.release", return_value="6.8.0-52-private-hostname"), \
                patch("pathlib.Path.read_text", return_value=info), \
                patch("time.clock_gettime", return_value=93780), \
                patch("os.sysconf", side_effect=[4096, 1048576]), patch("platform.node") as host:
            text = system_message()
            host.assert_not_called()
            self.assertEqual(text, "Ubuntu 24.04 | x86_64 | Kernel 6.8.0-52 | CPU Example CPU 4000 | "
                             "2 núcleos físicos | 4 CPUs lógicas | 4.0 GiB de RAM | Ligado há 1d 2h 3min | "
                             f"NexusIRC v{__version__}")

    def test_cpu_counts_distinct_sockets_and_omits_missing_topology(self):
        first = "processor : 0\nphysical id : 0\ncore id : 0\nmodel name : My  CPU"
        second = "processor : 1\nphysical id : 1\ncore id : 0"
        with patch("pathlib.Path.read_text", return_value=first + "\n\n" + second):
            self.assertEqual(cpu_details(), ("My CPU", 2))
        with patch("pathlib.Path.read_text", return_value=first + "\n\nprocessor : 1"):
            self.assertEqual(cpu_details(), ("My CPU", None))

    def test_missing_cpu_and_uptime_do_not_block_sharing(self):
        with patch("pathlib.Path.read_text", side_effect=OSError), \
                patch("time.clock_gettime", side_effect=OSError), \
                patch("platform.release", return_value="unknown"), \
                patch("os.cpu_count", return_value=1):
            text = system_message()
            self.assertIn("1 CPU lógica", text)
            self.assertNotIn("Ligado há", text)
            self.assertNotIn("físico", text)
            self.assertNotIn("Kernel", text)

    def test_short_uptime_and_unusual_processor_text(self):
        with patch("time.clock_gettime", return_value=59):
            self.assertEqual(uptime(), "Ligado há menos de 1min")
        with patch("pathlib.Path.read_text", return_value="model name : Chip\x01 " + "ç" * 350):
            text = system_message()
            self.assertIn("CPU Chip", text)
            self.assertNotIn("\x01", text)
            self.assertLessEqual(len(pack(f"PRIVMSG #teste :{text}")), 512)

    def test_export_never_contains_secret_fields_or_writes_twice(self):
        self.session()
        profile = replace(self.p, auto_connect=True, nick="Teste", aliases={"priv": "sensitive"},
                          trusted_certificate={"pem":"hidden"}, oper_user="topsecret", sasl_user="login",
                          channels="#linux, #teste", ignored=["segredo"], quit_message="privado")
        path = self.root / "backup.json"
        export_profiles([profile], path)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        row = json.loads(path.read_text())[0]
        self.assertEqual(row["channels"], "#linux, #teste")
        self.assertEqual(row["nick"], "Teste")
        self.assertTrue(set(row).isdisjoint({"id", "auto_connect", "trusted_certificate", "sasl_user",
                                             "oper_user", "ignored", "aliases", "quit_message", "auto_oper"}))
        self.assertFalse(Profile(**row).auto_connect)
        with self.assertRaises(FileExistsError):
            export_profiles([], path)

    def test_favorites_no_duplicates_and_existing_autojoin_preserved(self):
        self.session()
        self.p.channels = "#Other"
        dialog = NetworkList(self.w, self.s, True)
        for ch in ("#Teste", "#teste"):
            dialog.entry.setText(ch)
            dialog.add()
        self.assertEqual(dialog.items.count(), 1)
        dialog.items.item(0).setCheckState(Qt.CheckState.Checked)
        dialog.save()
        saved = load_profiles()[0]
        self.assertEqual(saved.favorites, ["#Teste"])
        self.assertEqual(saved.channels, "#Other, #Teste")
        next_dialog = NetworkList(self.w, self.s, True)
        next_dialog.items.setCurrentRow(0)
        next_dialog.items.item(0).setCheckState(Qt.CheckState.Unchecked)
        next_dialog.enter()
        self.sent.assert_called_once_with("JOIN #Teste")
        self.assertEqual(load_profiles()[0].channels, "#Other")

    def test_ignore_blocks_ctcp_notifications_channel_and_pvt_but_preserves_membership(self):
        self.session()
        menu = self.w.build_nick_menu(self.s, "#Teste", "Ana")
        next(a for a in menu.actions() if a.text() == "Ignorar nick").trigger()
        self.assertEqual(load_profiles()[0].ignored, ["Ana"])
        before = len(self.c.rows)
        self.receive(":ANA!a@b PRIVMSG #Teste :Eu, oi", ":ana!a@b PRIVMSG Eu :oi",
                     ":Ana!a@b PRIVMSG Eu :\x01PING 1\x01", ":Ana!a@b NOTICE Eu :oi")
        self.assertEqual(len(self.c.rows), before)
        self.assertNotIn("ana", self.s.convs)
        self.assertFalse(self.w.mentions)
        self.assertFalse(self.s.logs)
        self.assertEqual(self.w.badge_count, 0)
        self.receive(":Ana!a@b PART #Teste")
        self.assertNotIn("ana", self.c.nicks)
        dialog = NetworkList(self.w, self.s, False)
        dialog.items.setCurrentRow(0)
        dialog.remove_current()
        dialog.save()
        self.receive(":Ana!a@b PRIVMSG Eu :ola")
        self.assertIn("ana", self.s.convs)
        self.assertEqual(load_profiles()[0].ignored, [])

    def test_quiet_mode_mentions_private_exceptions_and_history(self):
        self.session()
        self.w.open_conv(self.s, STATUS)
        self.w.alerts["quiet"].setChecked(True)
        with patch.object(QApplication, "alert") as notify:
            self.receive(":Ana!a@b PRIVMSG #Teste :Eu, olha", ":Ana!a@b PRIVMSG Eu :privado")
            self.assertEqual(self.w.badge_count, 2)
            notify.assert_not_called()
            self.w.alerts["mentions"].setChecked(True)
            self.receive(":Ana!a@b PRIVMSG #Teste :Oi, Eu")
            notify.assert_called_once()
            self.assertFalse(alert_allowed(self.w.alerts, False, True))
            self.w.alerts["private"].setChecked(True)
            self.assertTrue(alert_allowed(self.w.alerts, False, True))
        dialog = MentionsDialog(self.w)
        self.assertEqual(dialog.items.count(), 2)
        dialog.entry.setText("olha")
        self.assertEqual(dialog.items.count(), 1)
        dialog.jump(dialog.items.item(0))
        self.assertEqual(self.w.active()[1], "#Teste")
        dialog.clear()
        self.assertFalse(self.w.mentions)
        reopened = MainWindow()
        self.addCleanup(reopened.close)
        self.assertTrue(reopened.alerts["quiet"].isChecked())

    def test_bans_route_list_and_recheck_authority(self):
        self.session()
        self.assertFalse(can_manage_bans(self.s, self.c))
        self.c.nicks["eu"] = "@Eu"
        self.assertTrue(can_manage_bans(self.s, self.c))
        dialog = self.w.bans = BansDialog(self.w, self.s, self.c)
        dialog.reload()
        self.sent.assert_called_once_with("MODE #Teste +b")
        self.receive(":irc 367 Eu #outra *!*@host Eu 123", ":irc 367 Eu #teste *!*@exemplo Eu 456",
                     ":irc 368 Eu #Teste :fim")
        self.assertEqual(dialog.items.count(), 1)
        dialog.items.setCurrentRow(0)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            dialog.change(False)
            self.sent.assert_has_calls([call("MODE #Teste -b *!*@exemplo"), call("MODE #Teste +b")])
            dialog.entry.setText("Nick!*@*")
            dialog.change(True)
            self.sent.assert_has_calls([call("MODE #Teste +b Nick!*@*"), call("MODE #Teste +b")])
        self.sent.reset_mock()
        dialog.entry.setText("*!*@*")
        def demote(*args):
            self.c.nicks["eu"] = "+Eu"
            return QMessageBox.StandardButton.Yes
        with patch.object(QMessageBox, "question", side_effect=demote):
            dialog.change(True)
        self.sent.assert_not_called()
        self.assertFalse(dialog.allowed())
