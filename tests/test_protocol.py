import unittest
from nexusirc.protocol import ChannelModes, parse, command_line, pack, fold, clean_text
from nexusirc.catalog import classify, OPER_CATALOG
from nexusirc.protocol import SERVICES

class ProtocolTests(unittest.TestCase):
    def test_whois_shortcuts(self):
        for text in ("/whois Amigo", "/WhOs @Amigo", "/w   +Amigo  "):
            self.assertEqual(command_line(text, "#canal"), ("WHOIS Amigo", None))
        self.assertEqual(command_line("/ww Amigo"), ("WHOIS Amigo Amigo", None))
        self.assertEqual(command_line("/whois irc.local Amigo")[0], "WHOIS irc.local Amigo")
        self.assertEqual(command_line("/w", "Amigo")[0], "WHOIS Amigo")
        self.assertEqual(command_line("/ww", "Amigo")[0], "WHOIS Amigo Amigo")
        self.assertEqual(command_line("/who #canal")[0], "WHO #canal")
        for invalid in ("/w", "/whois @", "/ww a b", "/whos a b c"):
            with self.assertRaises(ValueError):
                command_line(invalid, "#canal")

    def test_server_prefix_order_and_mode_parameters(self):
        modes = ChannelModes()
        modes.configure("PREFIX=(ohv)@%+")
        modes.configure("CHANMODES=beI,kf,l,mnt")
        self.assertEqual(modes.split("+@Ana"), ("@", "Ana"))
        self.assertEqual(modes.update("@+Ana", "@", False), "+Ana")
        self.assertEqual(modes.update("+Ana", "%", True), "%+Ana")
        changes = modes.changes("+bflo-hl+v", ["*!*@host", "flood", "20", "Ana", "Bia", "Caio"])
        self.assertEqual(list(changes), [("Ana", "@", True), ("Bia", "%", False), ("Caio", "+", True)])
        modes.configure("PREFIX=(qaohv)@")
        self.assertEqual(modes.prefixes, "@%+")

    def test_message(self):
        m = parse("@time=2026-01-01T00:00:00Z;foo=a\\sb :nick!user@host PRIVMSG #test :oi mundo")
        self.assertEqual((m.nick,m.command,m.params),("nick","PRIVMSG",("#test","oi mundo")))
        self.assertEqual(m.tags["foo"],"a b")
    def test_aliases(self):
        self.assertEqual(command_line("/ns IDENTIFY test")[0],"PRIVMSG NickServ :IDENTIFY test")
        self.assertEqual(command_line("/cs ACCESS #foo LIST")[0],"PRIVMSG ChanServ :ACCESS #foo LIST")
        self.assertEqual(command_line("/os AKILL LIST")[0],"PRIVMSG OperServ :AKILL LIST")
        self.assertEqual(command_line("/ns help",services={"ns":"Nicks"})[0],"PRIVMSG Nicks :help")
    def test_commands(self):
        self.assertEqual(command_line("oi","#x"),("PRIVMSG #x :oi","#x"))
        self.assertEqual(command_line("/msg test oi"),("PRIVMSG test :oi","test"))
        self.assertEqual(command_line("/part saindo","#x")[0],"PART #x :saindo")
        self.assertEqual(command_line("/raw STATS u")[0],"STATS u")
    def test_wire_safety(self):
        for invalid in ["X\nOPER x y","X\r\n","X\0","x"*511,"é"*260]:
            with self.assertRaises(ValueError):pack(invalid)
        self.assertEqual(pack("PING :x"),b"PING :x\r\n")
    def test_casefold_and_colors(self):
        self.assertEqual(fold("A[\\]^"),"a{|}~")
        self.assertEqual(clean_text("\x0304red\x0f"),"red")
    def test_catalog_and_privacy(self):
        self.assertEqual(set(SERVICES),{"ns","cs","ms","bs","hs","os","gs"})
        self.assertTrue(any(c[0]=="GLINE" for entries in OPER_CATALOG.values() for c in entries))
        self.assertEqual(classify("PRIVMSG NickServ :IDENTIFY x",["NickServ"]),(True,False))
        self.assertEqual(classify("OPER a b",[]),(True,False))
        self.assertEqual(classify("GLINE x 60 :reason",[]),(False,True))

if __name__=="__main__":unittest.main()
