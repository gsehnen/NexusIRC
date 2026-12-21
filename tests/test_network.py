import socket
import threading
import time
import unittest
from nexusirc.config import Profile
from nexusirc.network import IRCConnection
from nexusirc.protocol import DEFAULT_QUIT

class NetworkTests(unittest.TestCase):
    def test_quit_sent_once_before_close_and_no_reconnect(self):
        for command, expected in ((None, DEFAULT_QUIT), ("QUIT :Até amanhã!", "Até amanhã!")):
            with self.subTest(command=command), socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                listener.listen()
                listener.settimeout(3)
                profile = Profile(host="127.0.0.1", port=listener.getsockname()[1], tls=False)
                ready = threading.Event()
                statuses = []
                def status(text, online):
                    statuses.append(text)
                    if online:
                        ready.set()
                client = IRCConnection(profile, "", "", lambda msg: None, status)
                client.start()
                try:
                    with listener.accept()[0] as sock, sock.makefile("rb") as stream:
                        sock.settimeout(3)
                        for _ in range(3):
                            self.assertTrue(stream.readline())
                        sock.sendall(b":local CAP * LS :\r\n")
                        self.assertEqual(stream.readline(), b"CAP END\r\n")
                        sock.sendall(b":local 001 NexusUser :Bem-vindo\r\n")
                        self.assertTrue(ready.wait(2))
                        if command:
                            client.send(command)
                        else:
                            client.stop()
                        client.stop("segunda tentativa")
                        self.assertEqual(stream.readline(), f"QUIT :{expected}\r\n".encode())
                        self.assertEqual(stream.readline(), b"")
                        client.thread.join(2)
                        self.assertFalse(client.thread.is_alive())
                        self.assertFalse(any("Reconectando" in text for text in statuses))
                finally:
                    client.stop()
                    client.thread.join(2)

    def test_local_irc_session(self):
        listener=socket.socket(); listener.bind(("127.0.0.1",0)); listener.listen()
        port=listener.getsockname()[1]
        received=[]; messages=[]; statuses=[]; failures=[]
        done=threading.Event()
        def server():
            try:
                with listener.accept()[0] as conn:
                    conn.settimeout(5)
                    f=conn.makefile("rb")
                    def read():
                        line=f.readline().decode().strip()
                        received.append(line)
                        return line
                    def send(line):conn.sendall((line+"\r\n").encode())
                    self.assertEqual(read(),"CAP LS 302")
                    self.assertEqual(read(),"NICK tester")
                    self.assertEqual(read(),"USER nexus 0 * :NexusIRC")
                    send(":irc.local CAP * LS :server-time multi-prefix draft/oper-tag")
                    self.assertEqual(read(), "CAP REQ :draft/oper-tag multi-prefix server-time")
                    send(":irc.local CAP tester ACK :server-time multi-prefix draft/oper-tag")
                    self.assertEqual(read(),"CAP END")
                    send(":irc.local 001 tester :Welcome")
                    self.assertEqual(read(),"JOIN #test")
                    send("PING :abc")
                    send(":tester!u@h JOIN #test")
                    send("@draft/oper :admin!u@h NOTICE tester :aviso")
                    send(":friend!u@h PRIVMSG #test :hello")
                    for _ in range(2):read()
                    self.assertIn("PONG :abc",received)
                    self.assertIn("PRIVMSG #test :hello back",received)
            except Exception as exc: failures.append(exc)
            finally:done.set();listener.close()
        threading.Thread(target=server,daemon=True).start()
        p=Profile(host="127.0.0.1",port=port,tls=False,nick="tester",channels="#test",reconnect=False)
        c=IRCConnection(p,"","",messages.append,lambda t,r: statuses.append((t,r)))
        c.start()
        try:
            deadline=time.monotonic()+5
            while not c.ready and time.monotonic()<deadline:time.sleep(.02)
            self.assertTrue(c.ready)
            c.send("PRIVMSG #test :hello back")
            self.assertTrue(done.wait(6))
            self.assertFalse(failures,failures)
            deadline=time.monotonic()+2
            while not any(m.command=="PRIVMSG" for m in messages) and time.monotonic()<deadline:time.sleep(.02)
            self.assertTrue(any(m.params==("#test","hello") for m in messages))
            self.assertTrue(any(m.command == "NOTICE" and "draft/oper" in m.tags for m in messages))
            self.assertTrue(any(r for _,r in statuses))
        finally:c.stop();c.thread.join(2)

    def test_tls_required_for_password(self):
        statuses=[]
        c=IRCConnection(Profile(host="127.0.0.1",tls=False,reconnect=False),"secret","",lambda m:None,lambda t,r:statuses.append(t))
        c.start();c.thread.join(2)
        self.assertTrue(any("TLS" in s for s in statuses))
        self.assertFalse(c.ready)

if __name__=="__main__":unittest.main()
