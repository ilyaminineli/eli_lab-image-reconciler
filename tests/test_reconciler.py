from pathlib import Path
import tempfile
import unittest
from PIL import Image, ImageDraw
from main import ImageRecord, build_review_items, make_hashes, rank_candidates


class ReconcilerTests(unittest.TestCase):
    def test_identical_image_is_top_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            site_path, backup_path = Path(tmp) / "site.png", Path(tmp) / "backup.png"
            image = Image.new("RGB", (160, 120), "white")
            ImageDraw.Draw(image).rectangle((20, 20, 100, 90), fill="black")
            image.save(site_path)
            image.save(backup_path)
            site = ImageRecord(site_path, *make_hashes(site_path))
            backup = ImageRecord(backup_path, *make_hashes(backup_path))
            candidates = rank_candidates(site, [backup], threshold=12)
            self.assertEqual(candidates[0].phash_distance, 0)
            self.assertEqual(candidates[0].dhash_distance, 0)
            item = build_review_items([site], [backup], threshold=12)[0]
            self.assertEqual(item.suggestion, "HIGH")
            self.assertEqual(item.candidates[0].record.path, backup_path)

    def test_candidates_are_sorted_by_distance(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = [Path(tmp) / f"{i}.png" for i in range(3)]
            images = [Image.new("RGB", (100, 100), color) for color in ("white", "black", "red")]
            records = []
            for path, image in zip(paths, images):
                image.save(path)
                records.append(ImageRecord(path, *make_hashes(path)))
            candidates = rank_candidates(records[0], records, threshold=12)
            scores = [candidate.score for candidate in candidates]
            self.assertEqual(scores, sorted(scores))
            self.assertEqual(candidates[0].record.path, paths[0])

    def test_empty_backup_produces_no_candidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "site.png"
            Image.new("RGB", (32, 32), "blue").save(path)
            site = ImageRecord(path, *make_hashes(path))
            item = build_review_items([site], [], threshold=12)[0]
            self.assertEqual(item.suggestion, "NO MATCH")
            self.assertEqual(item.candidates, [])


if __name__ == "__main__":
    unittest.main()
