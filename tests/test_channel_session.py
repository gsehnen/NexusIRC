"""Real transport and Qt event loop against an IRC server on loopback."""
import os
import socket
import threading
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from nexusirc.app import MainWindow, STATUS
from nexusirc.config import Profile


class ChannelSessionTests(unittest.TestCase):
    def test_topic_fallback_and_part_over_tcp(self):
        app = QApplication.instance() or QApplication([])
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(6)
        self.addCleanup(listener.close)
        finished, failed = threading.Event(), []

        def server():
            try:
                with listener.accept()[0] as sock, sock.makefile("rb") as stream:
                    sock.settimeout(6)
                    def read():
                        return stream.readline().decode().strip()
                    def emit(*lines):
                        sock.sendall(("\r\n".join(lines) + "\r\n").encode())
                    self.assertEqual(read(), "CAP LS 302")
                    self.assertEqual(read(), "NICK tester")
                    self.assertTrue(read().startswith("USER "))
                    emit(":local CAP * LS :")
                    self.assertEqual(read(), "CAP END")
                    emit(":local 001 tester :Welcome")
                    self.assertEqual(read(), "JOIN #lab")
                    emit(":tester!user@host JOIN #lab", ":local 353 tester = #lab :tester @Ana",
                         ":local 366 tester #lab :end", "@+typing=active :Ana!a@b TAGMSG #lab")
                    self.assertEqual(read(), "MODE #lab")
                    emit(":local 324 tester #lab +nt")
                    self.assertEqual(read(), "TOPIC #lab")
                    emit(":local 332 tester #lab :Tópico de teste",
                         ":Ana!a@b PRIVMSG #lab :Olá, tester!")
                    self.assertEqual(read(), "PART #lab")
                    emit(":tester!user@host PART #lab", ":local 332 tester #lab :tarde")
            except Exception as exc:
                failed.append(exc)
            finally:
                finished.set()

        thread = threading.Thread(target=server, daemon=True)
        thread.start()
        with patch("nexusirc.app.load_profiles", return_value=[]):
            w = MainWindow()
        s = w.add_profile(Profile(host="127.0.0.1", port=listener.getsockname()[1],
                                  tls=False, nick="tester", channels="#lab", reconnect=False))
        w.open_conv(s, STATUS)
        w.start(s, "", "")

        def wait_for(condition):
            end = time.monotonic() + 7
            while time.monotonic() < end:
                app.processEvents()
                self.assertFalse(failed, failed)
                if condition():
                    return
                time.sleep(.01)
            self.fail("A sessão local não chegou ao estado esperado")

        try:
            wait_for(lambda: "@ menção" in w.chat.toPlainText())
            self.assertEqual(w.subtitle.text(), "Tópico de teste")
            self.assertTrue(w.topic_btn.isHidden())
            w.entry.setText("/part")
            w.submit()
            wait_for(lambda: finished.is_set() and "#lab" not in s.convs and not s.ready)
            self.assertEqual(w.current[1], STATUS)
            self.assertNotIn("TAGMSG", w.chat.toPlainText())
            self.assertEqual(s.logs[-1][-1], "Olá, tester!")
        finally:
            w.close()
            s.client.thread.join(2)
            thread.join(2)
