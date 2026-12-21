import base64
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from nexusirc.config import Profile
from nexusirc.network import IRCConnection


class TransportPolicyTests(unittest.TestCase):
    def test_minimum_tls_version_is_explicit_before_handshake(self):
        profile = Profile(host="irc.example.org", tls=True, reconnect=False)
        client = IRCConnection(profile, "", "", lambda m: None, lambda t, r: None)
        with patch("nexusirc.network.socket.create_connection") as connect, \
                patch("nexusirc.network.ssl.create_default_context") as defaults:
            context = defaults.return_value

            def handshake(raw, server_hostname):
                self.assertIs(raw, connect.return_value)
                self.assertEqual(server_hostname, profile.host)
                self.assertEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)
                raise ssl.SSLError("Fim da simulação")

            context.wrap_socket.side_effect = handshake
            with self.assertRaises(ssl.SSLError):
                client._session()
            defaults.assert_called_once_with()


@unittest.skipUnless(shutil.which("openssl"), "openssl necessário")
class TLSTest(unittest.TestCase):
    def test_verified_tls_pass_and_sasl(self):
        with tempfile.TemporaryDirectory() as directory:
            cert=Path(directory)/"cert.pem"; key=Path(directory)/"key.pem"
            subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-keyout",str(key),"-out",str(cert),"-days","1",
                            "-subj","/CN=localhost","-addext","subjectAltName=DNS:localhost"],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            serverctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);serverctx.load_cert_chain(cert,key)
            clientctx=ssl.create_default_context(cafile=str(cert))
            listener=socket.socket();listener.bind(("127.0.0.1",0));listener.listen()
            errors=[];finished=threading.Event(); statuses=[]
            joined = threading.Event()
            def server():
                try:
                    with serverctx.wrap_socket(listener.accept()[0],server_side=True) as conn:
                        conn.settimeout(5); f=conn.makefile("rb")
                        def read():return f.readline().decode().strip()
                        def send(x):conn.sendall((x+"\r\n").encode())
                        self.assertEqual(read(),"CAP LS 302")
                        self.assertEqual(read(),"PASS :user/network:example")
                        self.assertEqual(read(),"NICK test")
                        self.assertTrue(read().startswith("USER "))
                        send(":server CAP * LS :sasl=PLAIN server-time")
                        self.assertEqual(read(),"CAP REQ :sasl server-time")
                        send(":server CAP test ACK :sasl server-time")
                        self.assertEqual(read(),"AUTHENTICATE PLAIN")
                        send("AUTHENTICATE +")
                        self.assertEqual(base64.b64decode(read().split()[1]),b"\x00account\x00example")
                        send(":server 903 test :SASL successful")
                        self.assertEqual(read(),"CAP END")
                        send(":server 001 test :Welcome")
                        self.assertEqual(read(),"PRIVMSG MeuNickServ :IDENTIFY nick-test")
                        self.assertEqual(read(),"OPER lab oper-test")
                        self.assertEqual(read(),"JOIN #lab")
                        joined.set()
                        self.assertEqual(read(), "QUIT :Valeu, pessoal!")
                except Exception as exc:errors.append(exc)
                finally:listener.close();finished.set()
            threading.Thread(target=server,daemon=True).start()
            p=Profile(host="localhost",port=listener.getsockname()[1],tls=True,nick="test",sasl_user="account",reconnect=False)
            p.services["ns"] = "MeuNickServ"
            p.oper_user, p.auto_oper, p.identify_nick, p.channels = "lab", True, True, "#lab"
            c=IRCConnection(p,"user/network:example","example",lambda m:None,lambda t,r:statuses.append((t,r)),
                            nick_password="nick-test", oper_password="oper-test")
            with patch("nexusirc.network.ssl.create_default_context",return_value=clientctx):
                c.start()
                try:
                    self.assertTrue(joined.wait(6), errors)
                    c.stop("Valeu, pessoal!")
                    self.assertTrue(finished.wait(3))
                finally:c.stop();c.thread.join(2)
            self.assertFalse(errors,errors)
            self.assertIn(("Conectado via TLS",True),statuses)

if __name__=="__main__":unittest.main()
