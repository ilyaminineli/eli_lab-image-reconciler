# JIHANKI Image Reconciler

A local, non-destructive desktop utility for matching website media against an iPhone photo backup.

## What it does

1. Select a **site assets folder** containing legacy website filenames and compressed/resized copies.
2. Select an **iPhone backup folder**. The scanner includes all nested subfolders.
3. Recursively index supported images and compute perceptual hashes.
4. Rank up to five likely originals for every website image.
5. Review website and iPhone thumbnails side by side.
6. Confirm matches, mark assets unmatched, or leave suggestions pending.
7. Replace a group of selected website image contents in one batch, retaining each old website image in a backup folder.
8. Generate a plain-text filename mapping and a machine-readable JSON manifest for later code-reference refactoring.

Example mapping:

```text
taki_photos (22).png - 8.8.26.15.21.JPEG
```

The text log uses basenames only. The JSON manifest retains relative paths for precise handling when identical filenames exist in different subfolders.

## Requirements

- Python 3.10+
- Pillow
- ImageHash
- pillow-heif
- tkinter (included with most standard Windows Python installations)

Install dependencies:

```powershell
py -m pip install -r requirements.txt
```

Run:

```powershell
py main.py
```

## Persistent review sessions

Review decisions and candidate selections are automatically saved to `jihanki_image_review_session.json` in the selected website-assets folder. On the next run, the app offers to resume or start a fresh scan. A session is tied to the exact website and iPhone-backup folder paths.

The session retains confirmed matches, marked-unmatched decisions, selected candidates, candidate rankings, and completed website replacements.

## Visual review

The review window groups ambiguous suggestions first. Select a website asset on the left, then select a ranked iPhone-backup candidate in the middle. Thumbnails appear side by side.

- **Confirm selected candidate**: approve the current pair.
- **Mark website image unmatched**: record that no source match was found.
- **Reset decision**: return the item to pending review.
- **Next pending**: move to the next unreviewed item.
- **Replace website file with confirmed original**: replace one image after confirmation.
- **Batch replace…**: open the bulk-replacement checklist.
- **Save mapping log**: write the text and JSON mapping outputs.

## Batch replacement

The batch checklist preselects all un-replaced matches with an in-range candidate: HIGH, AMBIGUOUS, and REVIEW suggestions, plus manually confirmed matches. This follows the workflow where you have reviewed the in-range candidate set and want to accept the best-ranked candidate for each item.

You can deselect individual rows or clear the selection before proceeding. The app shows a final confirmation with the selected count and a filename preview. Every existing website asset is backed up before replacement. The iPhone original is never modified.

The website filename and extension are preserved. Same-format sources are copied byte-for-byte; different formats are converted to the website asset's existing format.

Already-replaced items are excluded from subsequent batch runs. Progress is autosaved after every successful replacement, so an interrupted batch can be resumed safely. Failures are written to `jihanki_batch_replacement_errors.txt`.

Supported replacement target formats: JPG/JPEG, PNG, WebP, TIFF and BMP. GIF and HEIC/HEIF website targets are not replaceable in this version. HEIC/HEIF source images are supported through `pillow-heif`.

## Matching

The first version uses perceptual hash (pHash) and difference hash (dHash). These work well for resizing, recompression, and format changes, but similar-looking photographs can still produce close hashes. Candidate ranking is a retrieval aid, not proof of identity.

Up to five candidates are shown. The app flags close alternatives and cases where multiple website files point to the same best original as AMBIGUOUS. Shared original images are allowed to replace multiple website assets; the checklist calls out those reused sources.

## Supported formats

Images: JPEG, PNG, WebP, TIFF, BMP, GIF (first frame), HEIC/HEIF through `pillow-heif`.

Videos are not scanned in this version.

## Output files

- `jihanki_image_matches.txt` — basename-only mapping log, pending suggestions, unmatched images, and replacement audit.
- `jihanki_image_matches.json` — confirmed mappings with exact relative paths, pending suggestions, and unmatched entries; intended for future code-reference refactoring.
- `jihanki_image_review_session.json` — autosaved review and replacement state.
- `.jihanki-reconciler-backups/` — original website assets backed up before replacement.
- `jihanki_batch_replacement_errors.txt` — created only if a batch has failures.

The tool does not rename image files or modify the iPhone backup. Batch replacement changes website image contents only, keeps existing filenames, and preserves each previous website file.
