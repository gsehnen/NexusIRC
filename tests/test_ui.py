import os
import unittest
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication
from nexusirc.app import MainWindow, CommandDialog, ProfileDialog, STATUS
from nexusirc.config import Profile
from nexusirc.protocol import parse

class UITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app=QApplication.instance() or QApplication([])
    def test_window_and_messages(self):
        with patch("nexusirc.app.load_profiles",return_value=[]):
            w=MainWindow()
        try:
            s=w.add_profile(Profile(name="Lab",host="localhost",nick="giovani"))
            w.tree.setCurrentItem(s.item)
            s.token=object()
            w.on_status(s.profile.id,s.token,"Connected",True)
            for line in [
                ":server 001 giovani :Welcome",":giovani!u@h JOIN #linux",
                ":server 353 giovani = #linux :@root +buddy giovani",
                ":server 366 giovani #linux :done",
                ":buddy!u@h PRIVMSG #linux :Oi <b>pessoal</b>",
                ":server 332 giovani #linux :Linux Lab",
                ":NickServ!services@localhost NOTICE giovani :Welcome to services",
            ]:w.on_message(s.profile.id,s.token,parse(line))
            self.assertEqual(w.current,(s.profile.id,"#linux"))
            self.assertEqual(w.nicks.count(),3)
            self.assertIn("Oi <b>pessoal</b>",w.chat.toPlainText())
            self.assertEqual(w.subtitle.text(),"Linux Lab")
            self.assertIn(s.key("NickServ"),s.convs)
            s.oper=True
            d=CommandDialog(w,s,"#linux")
            self.assertGreaterEqual(d.group.count(),4)
            d.close()
            d=ProfileDialog(w,s.profile);d.close()
        finally:w.close()

if __name__=="__main__":unittest.main()
