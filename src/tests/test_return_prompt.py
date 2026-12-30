"""Exercise the reminder without activating a real window or touching GOH."""
import tkinter as tk
from unittest import TestCase
from unittest.mock import Mock, patch

from manager import Manager
import return_prompt


class ReturnPromptTests(TestCase):
    def setUp(self):
        app=self.app=Manager.__new__(Manager)
        try:
            tk.Tk.__init__(app)
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(app.destroy)
        app.withdraw()
        app.scale=1.5
        app.art_root=None
        app.focus_results=Mock()
        self.game=self.enterContext(patch.object(return_prompt,'game',return_value=None))
        self.present=self.enterContext(patch.object(return_prompt,'present_results'))

    def click(self,win,text):
        def buttons(parent):
            for child in parent.winfo_children():
                if isinstance(child,tk.Button):
                    yield child
                yield from buttons(child)
        next(button for button in buttons(win) if button['text']==text).invoke()

    def test_single_independent_prompt_and_open_existing_commander(self):
        self.game.return_value=(123,456,0,0,1920,1080)
        win=return_prompt.show(self.app)
        self.assertIs(win,return_prompt.show(self.app))
        self.present.assert_called_once_with(win)
        self.assertFalse(win.transient())
        self.assertFalse(win.grab_current())
        self.assertFalse(win.attributes('-topmost'))
        self.app.focus_results.assert_not_called()
        self.click(win,'Open Joint Command')
        self.assertFalse(win.winfo_exists())
        self.app.focus_results.assert_called_once_with()

    def test_later_and_session_cleanup_do_not_reopen_commander(self):
        win=return_prompt.show(self.app)
        self.click(win,'Later')
        self.assertFalse(win.winfo_exists())
        again=return_prompt.show(self.app)
        self.assertIsNot(win,again)
        return_prompt.dismiss(self.app)
        return_prompt.dismiss(self.app)
        self.assertFalse(again.winfo_exists())
        self.app.focus_results.assert_not_called()
