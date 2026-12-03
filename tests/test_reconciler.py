from pathlib import Path
import json
import tempfile
import unittest

from PIL import Image, ImageDraw

from main import (
    Candidate,
    ImageRecord,
    ReviewItem,
    batch_replacement_entries,
    build_review_items,
    load_review_session,
    make_hashes,
    rank_candidates,
    replace_site_image,
    save_review_session,
    write_report,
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

    def test_batch_entries_include_all_in_range_categories_and_manual_confirmations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_root, backup_root = root / "site", root / "backup"
            site_root.mkdir()
            backup_root.mkdir()

            def make_item(name, category, in_range=True, decision="pending",
                          replaced=False, extension=".jpg"):
                site_path = site_root / f"{name}{extension}"
                source_path = backup_root / f"{name}-source.jpg"
                Image.new("RGB", (40, 40), "blue").save(site_path, format="JPEG" if extension == ".jpg" else "GIF")
                Image.new("RGB", (40, 40), "red").save(source_path, format="JPEG")
                candidate = Candidate(ImageRecord(source_path, None, None), 0, 1, 1, in_range)
                item = ReviewItem(ImageRecord(site_path, None, None), [candidate], category)
                item.decision = decision
                if decision == "confirmed":
                    item.decision_candidate_index = 0
                if decision == "unmatched":
                    item.decision_candidate_index = None
                if replaced:
                    item.replacement_backup = site_root / ".jihanki-reconciler-backups" / site_path.name
                return item

            items = [
                make_item("high", "HIGH"),
                make_item("ambiguous", "AMBIGUOUS"),
                make_item("review", "REVIEW"),
                make_item("manual", "HIGH", in_range=False, decision="confirmed"),
                make_item("unmatched", "AMBIGUOUS", decision="unmatched"),
                make_item("done", "HIGH", replaced=True),
                make_item("outside", "NO MATCH", in_range=False),
                make_item("gif-target", "HIGH", extension=".gif"),
            ]
            entries = batch_replacement_entries(items)
            selected_names = {item.site.path.stem for item, _candidate, _category in entries}
            self.assertEqual(selected_names, {"high", "ambiguous", "review", "manual"})

    def test_mapping_log_uses_basenames_and_json_keeps_relative_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_root = root / "site"
            backup_root = root / "backup"
            site_folder = site_root / "old-folder"
            backup_folder = backup_root / "iphone-folder"
            site_folder.mkdir(parents=True)
            backup_folder.mkdir(parents=True)

            site_path = site_folder / "legacy-image.jpg"
            backup_path = backup_folder / "11.8.26.14.44.JPEG"
            Image.new("RGB", (80, 60), "blue").save(site_path)
            Image.new("RGB", (80, 60), "blue").save(backup_path)

            site_record = ImageRecord(site_path, *make_hashes(site_path))
            backup_record = ImageRecord(backup_path, *make_hashes(backup_path))
            item = build_review_items([site_record], [backup_record], 12)[0]
            item.decision = "confirmed"
            item.decision_candidate_index = 0

            report = write_report(site_root, backup_root, [item], [], [], 1, 1, 12)
            report_text = report.read_text(encoding="utf-8")
            self.assertIn("legacy-image.jpg - 11.8.26.14.44.JPEG", report_text)
            self.assertNotIn("old-folder/legacy-image.jpg - iphone-folder/", report_text)

            manifest = json.loads((site_root / "jihanki_image_matches.json").read_text(encoding="utf-8"))
            mapping = manifest["confirmed_mappings"][0]
            self.assertEqual(mapping["website_relative_path"], "old-folder/legacy-image.jpg")
            self.assertEqual(mapping["original_relative_path"], "iphone-folder/11.8.26.14.44.JPEG")


if __name__ == "__main__":
    unittest.main()
