from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from PIL import Image, ImageDraw

import battle_exit


SCENE = 'GUI: Activate page page_scene_game_multi'
RESULT = 'GUI: Activate page eGUI_PageGameResult'
HOME = 'GUI: Activate page page_main'


class ScoreboardTests(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.home = Path(folder)
        self.log = self.home/'log'/'game.log'
        self.log.parent.mkdir()
        self.log.touch()
        self.click = self.enterContext(patch.object(battle_exit, 'click_exit',
                                                     side_effect=lambda current: current()))

    def log_lines(self, *lines):
        with self.log.open('ab') as stream:
            for line in lines:
                stream.write(('[00:01:00] '+line+'\r\n').encode())

    def test_only_once_on_fresh_stopped_game(self):
        self.log_lines(SCENE, 'Game stopped', RESULT)
        watch = battle_exit.Watch(self.home, 'A')
        watch.poll(1)
        self.log_lines(SCENE, RESULT)
        watch.poll(2)
        self.click.assert_not_called()
        self.log_lines('GameThreadStop', RESULT)
        watch.poll(3)
        watch.poll(4)
        self.click.assert_called_once()
        self.log_lines(HOME, SCENE, 'Game stopped', RESULT)
        watch.poll(5)
        self.assertTrue(watch.done)
        self.click.assert_called_once()

    def test_never_click_an_unrelated_dialog_or_manually_closed_result(self):
        watch = battle_exit.Watch(self.home, 'A')
        self.log_lines(SCENE, 'Game stopped', RESULT, 'GUI: Activate page eGUI_SimpleDialogPopup')
        watch.poll(1)
        self.log_lines(RESULT, 'GUI: Close active overlay page eGUI_PageGameResult')
        watch.poll(2)
        self.click.assert_not_called()

    def test_recheck_page_immediately_before_click(self):
        watch = battle_exit.Watch(self.home, 'A')
        self.log_lines(SCENE, 'Game stopped', RESULT)
        def leave(current):
            self.log_lines(HOME)
            return current()
        self.click.side_effect = leave
        watch.poll(1)
        self.assertFalse(watch.clicked)
        self.assertTrue(watch.done)

    def test_no_click_after_timeout(self):
        watch = battle_exit.Watch(self.home, 'A')
        self.log_lines(SCENE, 'Game stopped', RESULT)
        self.click.side_effect = lambda current: False
        watch.poll(1)
        watch.poll(92)
        self.click.assert_called_once()
        self.assertTrue(watch.done)

    def test_find_one_framed_button_and_reject_ambiguous_controls(self):
        image = Image.new('RGB',(1920,1080),'black')
        draw = ImageDraw.Draw(image)
        def button(y):
            draw.rectangle((860,y,1060,y+40),outline='#967e48',width=2)
            draw.text((945,y+12),'EXIT',fill='#bc9855')
        self.assertIsNone(battle_exit.exit_button(image))
        button(730)
        x,y = battle_exit.exit_button(image)
        self.assertAlmostEqual(x,960,delta=2)
        self.assertAlmostEqual(y,750,delta=2)
        button(820)
        self.assertIsNone(battle_exit.exit_button(image))
