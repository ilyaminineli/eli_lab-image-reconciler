from pathlib import Path
import json
import tempfile
import unittest

from PIL import Image, ImageDraw

from main import (
    Candidate, ImageRecord, ReviewItem, batch_replacement_entries,
    build_review_items, load_review_session, make_hashes, migrate_site_image,
    rank_candidates, save_review_session, write_report,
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
            site_root, backup_root = root / "site", root / "backup"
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
            self.assertEqual(loaded["items"][0].decision, "confirmed")
            self.assertEqual(loaded["items"][0].candidates[0].record.path, backup_path.resolve())

    def test_migration_renames_and_converts_to_website_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_root, backup_root = root / "site", root / "backup"
            site_root.mkdir()
            backup_root.mkdir()
            old_path = site_root / "taki_photos (67).png"
            original_path = backup_root / "11.8.26.20.03-5.JPEG"
            Image.new("RGB", (64, 64), "blue").save(old_path, format="PNG")
            old_bytes = old_path.read_bytes()
            Image.new("RGB", (64, 64), "red").save(original_path, format="JPEG")

            new_path, archived_path = migrate_site_image(old_path, original_path, site_root, backup_root)

            self.assertEqual(new_path.name, "11.8.26.20.03-5.png")
            self.assertTrue(new_path.is_file())
            self.assertFalse(old_path.exists())
            self.assertEqual(archived_path.read_bytes(), old_bytes)
            with Image.open(new_path) as migrated:
                self.assertEqual(migrated.format, "PNG")
                red, green, blue = migrated.convert("RGB").getpixel((30, 30))
                self.assertGreater(red, 200)
                self.assertLess(green, 80)
                self.assertLess(blue, 80)
            self.assertTrue(original_path.is_file())

    def test_migration_refuses_existing_canonical_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_root, backup_root = root / "site", root / "backup"
            site_root.mkdir()
            backup_root.mkdir()
            old_path = site_root / "legacy.png"
            dest = site_root / "canonical.png"
            source = backup_root / "canonical.JPG"
            Image.new("RGB", (20, 20), "blue").save(old_path)
            Image.new("RGB", (20, 20), "green").save(dest)
            Image.new("RGB", (20, 20), "red").save(source)
            with self.assertRaises(FileExistsError):
                migrate_site_image(old_path, source, site_root, backup_root)
            self.assertTrue(old_path.exists())
            self.assertTrue(dest.exists())

    def test_batch_entries_include_in_range_and_manual_confirmations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_root, backup_root = root / "site", root / "backup"
            site_root.mkdir()
            backup_root.mkdir()

            def make_item(name, category, in_range=True, decision="pending",
                          replaced=False):
                site_path = site_root / f"{name}.jpg"
                source_path = backup_root / f"{name}-source.JPEG"
                Image.new("RGB", (40, 40), "blue").save(site_path, format="JPEG")
                Image.new("RGB", (40, 40), "red").save(source_path, format="JPEG")
                candidate = Candidate(ImageRecord(source_path, None, None), 0, 1, 1, in_range)
                item = ReviewItem(ImageRecord(site_path, None, None), [candidate], category)
                item.decision = decision
                if decision == "confirmed":
                    item.decision_candidate_index = 0
                if replaced:
                    item.replacement_new_path = site_root / f"{name}-source.jpg"
                    item.replacement_backup = site_root / ".jihanki-reconciler-backups" / site_path.name
                return item

            items = [
                make_item("high", "HIGH"),
                make_item("ambiguous", "AMBIGUOUS"),
                make_item("review", "REVIEW"),
                make_item("manual", "HIGH", in_range=False, decision="confirmed"),
                make_item("done", "HIGH", replaced=True),
            ]
            # The candidate target paths are distinct and do not already exist.
            entries = batch_replacement_entries(items)
            selected_names = {item.site.path.stem for item, _candidate, _category in entries}
            self.assertEqual(selected_names, {"high", "ambiguous", "review", "manual"})

    def test_mapping_log_and_manifest_record_legacy_to_new_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_root, backup_root = root / "site", root / "backup"
            site_dir, backup_dir = site_root / "old-folder", backup_root / "iphone-folder"
            site_dir.mkdir(parents=True)
            backup_dir.mkdir(parents=True)
            site_path = site_dir / "taki_photos (67).png"
            backup_path = backup_dir / "11.8.26.20.03-5.JPEG"
            Image.new("RGB", (80, 60), "blue").save(site_path)
            Image.new("RGB", (80, 60), "blue").save(backup_path)
            site_record = ImageRecord(site_path, *make_hashes(site_path))
            backup_record = ImageRecord(backup_path, *make_hashes(backup_path))
            item = build_review_items([site_record], [backup_record], 12)[0]
            item.decision = "confirmed"
            item.decision_candidate_index = 0

            report = write_report(site_root, backup_root, [item], [], [], 1, 1, 12)
            report_text = report.read_text(encoding="utf-8")
            self.assertIn("taki_photos (67).png - 11.8.26.20.03-5.png", report_text)

            manifest = json.loads((site_root / "jihanki_image_matches.json").read_text(encoding="utf-8"))
            mapping = manifest["confirmed_mappings"][0]
            self.assertEqual(mapping["website_relative_path"], "old-folder/taki_photos (67).png")
            self.assertEqual(mapping["replacement_filename"], "11.8.26.20.03-5.png")
            self.assertEqual(mapping["replacement_relative_path"], "old-folder/11.8.26.20.03-5.png")
            self.assertEqual(mapping["migration_status"], "pending")


if __name__ == "__main__":
    unittest.main()
