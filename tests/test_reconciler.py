from pathlib import Path
import tempfile
import unittest

from PIL import Image, ImageDraw

from main import (
    ImageRecord,
    build_review_items,
    load_review_session,
    make_hashes,
    rank_candidates,
    replace_site_image,
    save_review_session,
)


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

    def test_session_round_trip_preserves_confirmed_decisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_root = root / "site"
            backup_root = root / "backup"
            site_root.mkdir()
            backup_root.mkdir()
            site_path = site_root / "legacy.png"
            backup_path = backup_root / "8.8.26.15.21.JPEG"
            Image.new("RGB", (80, 60), "white").save(site_path)
            Image.new("RGB", (80, 60), "white").save(backup_path)
            site_record = ImageRecord(site_path, *make_hashes(site_path))
            backup_record = ImageRecord(backup_path, *make_hashes(backup_path))
            item = build_review_items([site_record], [backup_record], 12)[0]
            item.decision = "confirmed"
            item.decision_candidate_index = 0
            save_review_session(site_root, backup_root, [item], [], [], 1, 1, 12)

            loaded = load_review_session(site_root, backup_root)
            self.assertEqual(len(loaded["items"]), 1)
            self.assertEqual(loaded["items"][0].decision, "confirmed")
            self.assertEqual(loaded["items"][0].candidates[0].record.path, backup_path.resolve())

    def test_replace_converts_original_and_preserves_site_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_root = root / "site"
            backup_root = root / "backup"
            site_root.mkdir()
            backup_root.mkdir()
            site_path = site_root / "legacy.jpg"
            backup_path = backup_root / "iphone-original.png"

            Image.new("RGB", (64, 64), "blue").save(site_path, format="JPEG")
            previous_bytes = site_path.read_bytes()
            Image.new("RGB", (64, 64), "red").save(backup_path, format="PNG")

            saved_original = replace_site_image(site_path, backup_path, site_root, backup_root)

            self.assertTrue(site_path.is_file())
            self.assertEqual(site_path.suffix, ".jpg")
            self.assertEqual(saved_original.read_bytes(), previous_bytes)
            with Image.open(site_path) as replaced:
                self.assertEqual(replaced.format, "JPEG")
                red, green, blue = replaced.convert("RGB").getpixel((30, 30))
                self.assertGreater(red, 200)
                self.assertLess(green, 80)
                self.assertLess(blue, 80)


if __name__ == "__main__":
    unittest.main()
