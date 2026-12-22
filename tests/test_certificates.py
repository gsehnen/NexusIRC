"""End-to-end TLS pinning tests with ephemeral self-signed ZNC-like servers."""
from pathlib import Path
from unittest.mock import patch
import os
import shutil
import socket
import ssl
import subprocess
import tempfile
import unittest

from nexusirc.config import Profile
from nexusirc.network import IRCConnection, certificate_for, fingerprint


@unittest.skipUnless(shutil.which("openssl"), "Requer OpenSSL")
class SelfSignedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.certs = []
        for version in ("one", "two"):
            file = Path(directory.name) / version
            key, cert = file.with_suffix(".key"), file.with_suffix(".pem")
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                            "-keyout", str(key), "-out", str(cert), "-days", "1",
                            "-subj", "/CN=znc.local"], check=True, capture_output=True)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            cls.certs.append((context, cert.read_text()))

    def setUp(self):
        self.listener = socket.socket()
        self.addCleanup(self.listener.close)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen()
        self.listener.settimeout(4)
        self.p = Profile(host="127.0.0.1", port=self.listener.getsockname()[1], reconnect=True,
                         ask_pass=True, channels="#nexusirc")
        self.status = []
        self.asked = []

    def start(self, approve=False):
        def confirm(pem, decision):
            self.asked.append(pem)
            decision.put(approve)
        self.client = IRCConnection(self.p, "example", "", lambda m: None,
                                    lambda t, ready: self.status.append(t), on_certificate=confirm)
        self.client.start()
        self.addCleanup(self.client.thread.join, 2)
        self.addCleanup(self.client.stop)

    def incoming(self, cert=0):
        sock = self.listener.accept()[0]
        sock.settimeout(4)
        return self.certs[cert][0].wrap_socket(sock, server_side=True)

    def challenge(self):
        with self.assertRaises(ssl.SSLError):
            self.incoming()
        with self.incoming() as probe:
            self.assertEqual(probe.recv(1), b"")  # inspection sends no IRC bytes

    def assert_blocked(self):
        self.client.thread.join(3)
        self.assertFalse(self.client.thread.is_alive())
        self.assertTrue(any("bloqueada" in t for t in self.status), self.status)
        self.assertFalse(any("Reconectando" in t for t in self.status))

    def test_declining_does_not_register_or_retry(self):
        self.start()
        self.challenge()
        self.assert_blocked()
        self.assertEqual(self.asked, [self.certs[0][1]])
        self.assertFalse(self.p.trusted_certificate)

    def test_accept_then_register_and_join_on_verified_connection(self):
        self.start(True)
        self.challenge()
        with self.incoming() as conn, conn.makefile("rb") as stream:
            first = [stream.readline().decode().strip() for _ in range(4)]
            self.assertEqual(first, ["CAP LS 302", "PASS :example", "NICK NexusUser",
                                     "USER nexus 0 * :NexusIRC"])
            conn.sendall(b":local CAP * LS :\r\n:local 001 NexusUser :Bem-vindo\r\n")
            self.assertEqual(stream.readline(), b"CAP END\r\n")
            self.assertEqual(stream.readline(), b"JOIN #nexusirc\r\n")
            self.client.stop()
        self.assertEqual(self.p.trusted_certificate, certificate_for(self.p, self.certs[0][1]))
        self.assertEqual(len(fingerprint(self.asked[0]).split(":")), 32)

    def test_changed_certificate_never_falls_back_to_new_prompt(self):
        self.p.trusted_certificate = certificate_for(self.p, self.certs[0][1])
        self.start(True)
        with self.assertRaises(ssl.SSLError):
            self.incoming(1)
        self.assert_blocked()
        self.assertFalse(self.asked)

    def test_saved_znc_login_on_an_approved_tls_server(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from nexusirc.app import MainWindow
        from nexusirc.auth import secret_id

        self.app = QApplication.instance() or QApplication([])
        self.p.trusted_certificate = certificate_for(self.p, self.certs[0][1])
        self.p.saved_pass, self.p.ask_pass, self.p.auto_connect = True, False, True
        with patch("nexusirc.app.load_profiles", return_value=[self.p]), \
                patch("nexusirc.app.CredentialsDialog") as prompt, \
                patch("keyring.backends.SecretService.Keyring") as keyring:
            window = MainWindow()
            self.addCleanup(window.close)
            backend = keyring.return_value
            backend.get_password.return_value = "login/rede:senha de teste"
            window.setup_first_run()
            prompt.assert_not_called()
            backend.get_password.assert_called_once_with("NexusIRC", secret_id(self.p, "pass"))
            with self.incoming() as conn, conn.makefile("rb") as stream:
                self.assertEqual(stream.readline(), b"CAP LS 302\r\n")
                self.assertEqual(stream.readline(), b"PASS :login/rede:senha de teste\r\n")
                self.assertEqual(stream.readline(), b"NICK NexusUser\r\n")
                window.disconnect_current()

    def test_old_pin_not_reused_at_different_port(self):
        self.p.trusted_certificate = certificate_for(self.p, self.certs[0][1])
        self.p.trusted_certificate["port"] += 1
        self.start(True)
        with self.listener.accept()[0] as conn:
            self.assertEqual(conn.recv(1), b"")
        self.assert_blocked()

    def test_other_certificate_errors_do_not_offer_exception(self):
        error = ssl.SSLCertVerificationError("hostname mismatch")
        error.verify_code = 62
        with patch("nexusirc.network.ssl.create_default_context") as create, \
                patch("nexusirc.network.ssl.get_server_certificate") as probe:
            create.return_value.wrap_socket.side_effect = error
            self.start(True)
            self.assert_blocked()
            probe.assert_not_called()
            self.assertFalse(self.asked)
