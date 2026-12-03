from pathlib import Path
from PIL import Image
import tempfile
import unittest

from main import make_hashes, find_match, ImageRecord


class ReconcilerTests(unittest.TestCase):
    def test_identical_image_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            path_a = Path(tmp) / "a.png"
            path_b = Path(tmp) / "b.png"
            image = Image.new("RGB", (160, 120), "white")
            image.save(path_a)
            image.save(path_b)
            ph_a, dh_a = make_hashes(path_a)
            ph_b, dh_b = make_hashes(path_b)
            self.assertEqual(int(ph_a - ph_b), 0)
            result = find_match(ImageRecord(path_a, ph_a, dh_a),
                                [ImageRecord(path_b, ph_b, dh_b)], 12)
            self.assertEqual(result.confidence, "HIGH")
            self.assertEqual(result.backup, path_b)


if __name__ == "__main__":
    unittest.main()
