from struct import pack,pack_into
from unittest import TestCase
from unittest.mock import Mock

from preview3d import Viewer,diffuse_image


class PreviewAssetTests(TestCase):
    def test_mips_and_missing_level(self):
        # Solid red 8x8 DXT1 with a green 4x4 authored mip.
        header=bytearray(128)
        header[:4]=b'DDS '
        pack_into('<7I',header,4,124,0xA1007,8,8,32,0,2)
        pack_into('<II4s',header,76,32,4,b'DXT1')
        red=pack('<HHI',0xf800,0,0)*4
        green=pack('<HHI',0x07e0,0,0)
        self.assertEqual(diffuse_image(header+red+green,4).getpixel((0,0)),(0,255,0,255))
        self.assertEqual(diffuse_image(header+red,4).getpixel((0,0)),(255,0,0,255))
        self.assertEqual(diffuse_image(header+red+green,8).getpixel((0,0)),(255,0,0,255))

    def test_resize_releases_color_and_depth_buffers(self):
        viewer=Viewer.__new__(Viewer)
        color,depth=Mock(),Mock()
        viewer.canvas=canvas=Mock(color_attachments=(color,),depth_attachment=depth)
        viewer.release_canvas()
        viewer.release_canvas()
        for resource in (canvas,color,depth):
            resource.release.assert_called_once_with()
