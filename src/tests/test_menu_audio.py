from io import BytesIO
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile
import soundfile as sf
import goh_ui
from manager import game_root


class MenuAudio(TestCase):
    def test_all_durations_and_levels(self):
        root=game_root()/'resource'
        with ZipFile(root/'sound/sound.pak') as archive:
            for cue in ('ui_click','misc_gui_select'):
                source,rate=sf.read(BytesIO(archive.read('gui/'+cue+'.wav')))
                for percent in range(90,111):
                    data=goh_ui.sound_buffer(root,cue,percent)
                    samples,hz=sf.read(BytesIO(data.raw))
                    self.assertTrue(.9<=rate/hz<=1.1)
                    self.assertAlmostEqual(rate/hz,percent/100,delta=.0001)
                    self.assertLessEqual(abs(samples-source*.1875).max(),1/32768)

    def test_each_activation_samples_duration(self):
        root=game_root()
        with patch.object(goh_ui.random,'randint',side_effect=[90,110]) as draw, \
             patch.object(goh_ui,'sound_buffer',return_value=None) as buffer:
            for _ in range(2):
                goh_ui.menu_action(root,lambda:None)()
            goh_ui._audio.submit(lambda:None).result(timeout=5)
            self.assertEqual(draw.call_count,2)
            self.assertEqual([c.args[1:] for c in buffer.call_args_list],
                             [('ui_click',90),('ui_click',110)])
