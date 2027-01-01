import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import rawpy
from PIL import Image

from organizer.ai import frames


class RawTests(unittest.TestCase):
    @patch("rawpy.imread")
    def test_broken_embedded_retry(self, opened):
        raw = opened.return_value.__enter__.return_value
        raw.sizes = SimpleNamespace(width=40, height=20, flip=0)
        raw.extract_thumb.return_value = SimpleNamespace(format=rawpy.ThumbFormat.JPEG, data=b"broken")
        raw.postprocess.return_value = np.zeros((10, 20, 3), dtype=np.uint8)
        for suffix in ("Cr3", "CR2", "aRw", "NEF"):
            row = dict(format="RAW", preview="embedded-jpeg", path="相机.1." + suffix)
            with frames.decode(row, b"mock", edge=8)[0] as image:
                self.assertEqual(image.size, (8, 4))
        self.assertEqual(raw.postprocess.call_count, 4)

    @patch("rawpy.imread")
    def test_limits_and_permission_are_terminal(self, opened):
        raw = opened.return_value.__enter__.return_value
        raw.sizes = SimpleNamespace(width=100000, height=100000, flip=0)
        row = dict(format="RAW", path="test.dng")
        with self.assertRaises(Image.DecompressionBombError):
            frames.decode(row, b"mock")
        raw.sizes.width = 10
        raw.extract_thumb.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            frames.decode(row, b"mock")
        raw.postprocess.assert_not_called()

    @patch("rawpy.imread")
    def test_rotation_once(self, opened):
        raw = opened.return_value.__enter__.return_value
        raw.sizes = SimpleNamespace(width=40, height=20, flip=6)
        for orientation in (None, 6):
            buf = io.BytesIO()
            with Image.new("RGB", (40,20), "red") as im:
                im.paste("blue", (20,0,40,20))
                exif = Image.Exif()
                if orientation:
                    exif[274] = orientation
                im.save(buf, "JPEG", exif=exif)
            raw.extract_thumb.return_value = SimpleNamespace(format=rawpy.ThumbFormat.JPEG, data=buf.getvalue())
            with frames.decode(dict(format="RAW",path="test.cr2"), b"mock")[0] as image:
                self.assertEqual(image.size, (20,40))
                self.assertGreater(image.getpixel((10,5))[0], 200)
                self.assertGreater(image.getpixel((10,35))[2], 200)
        raw.postprocess.assert_not_called()
