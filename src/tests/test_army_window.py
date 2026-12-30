from unittest import TestCase
from unittest.mock import Mock, patch
import goh_window as window


class ArmyGeometryTests(TestCase):
    def test_live_resize_waits_for_release_and_visible_tiles(self):
        from planner import Planner
        p=Mock(sizing=True,jobs=None,reveal_job=None,node_job=None)
        p.frame.width.return_value=1920
        p.frame.height.return_value=1080
        p.area.winfo_width.return_value=1600
        p.area.winfo_height.return_value=900
        Planner.apply_size(p)
        p.refresh.assert_not_called()
        p.sizing=False
        Planner.apply_size(p)
        p.refresh.assert_called_once()
        p.store.pending=[('visible',4)]
        Planner.reveal_size(p)
        p.resize_preview.close.assert_not_called()
        p.store.pending=[('prefetch',None)]
        Planner.reveal_size(p)
        p.resize_preview.close.assert_called_once()

    def test_return_to_original_size_reuses_frame(self):
        from planner import Planner
        p=Mock(sizing=False,jobs=None,reveal_job=None)
        p.frame.width.return_value=p.area.winfo_width.return_value=1920
        p.frame.height.return_value=p.area.winfo_height.return_value=1080
        Planner.apply_size(p)
        p.refresh.assert_not_called()
        p.after_idle.assert_called_once_with(p.reveal_size)

    def test_three_quarters_on_owner_monitor(self):
        def bounds(handle,pointer):
            info=pointer._obj
            info.monitor=window.wt.RECT(-3840,0,0,2160)
            info.work=window.wt.RECT(-3840,0,0,2120)
            return True
        with patch.object(window,'monitor_from_window',return_value=1), patch.object(window,'get_monitor_info',bounds):
            self.assertEqual(window.army_geometry(Mock()),(2880,1620,-3360,250))

    def test_wide_and_portrait_displays(self):
        for width,height in [(3440,1440),(1080,1920),(1920,1080),(1366,768)]:
            w,h=window.fit_army(width*3//4,height*3//4)
            self.assertEqual(9*w,16*h)
            self.assertLessEqual(w,width*.75)
            self.assertLessEqual(h,height*.75)
            self.assertTrue(w+16>width*.75 or h+9>height*.75)
