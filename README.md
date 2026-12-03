# JIHANKI Image Reconciler

A local, non-destructive desktop utility for matching website media against an iPhone photo backup.

## What it does

1. Select a **site assets folder** containing legacy website filenames and compressed/resized copies.
2. Select an **iPhone backup folder**. The scanner includes all nested subfolders.
3. Recursively index supported images and compute perceptual hashes.
4. Rank up to five likely originals for every website image.
5. Open a **visual review window** with website and backup thumbnails side by side.
6. Confirm the correct candidate, mark an item unmatched, or leave it pending.
7. Optionally replace the website image content with the selected, confirmed iPhone original while preserving the website filename and extension.
8. Save a plain-text mapping log for manual code refactoring.

Example confirmed mapping:

```text
taki_photos (22).png - 8.8.26.15.21.JPEG
```

The tool does not rename website files or modify anything in the iPhone backup. All processing is local; no files are uploaded.

## Requirements

- Python 3.10+
- Pillow
- ImageHash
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

Review decisions and the current candidate selection are automatically saved to:

`jihanki_image_review_session.json`

The session is stored in the selected website-assets folder. On the next run, the app offers to resume the previous review or start a fresh scan. A session is tied to the exact website and backup folder paths; choose the same folders to resume it.

The session retains confirmed matches, marked-unmatched decisions, selected candidates, and candidate rankings. The source files are not changed by session saves.

## Visual review

The review window groups ambiguous suggestions first. Select a website asset on the left, then select a ranked iPhone-backup candidate in the middle. The two thumbnails appear side by side on the right.

- **Confirm selected candidate**: approve the currently selected pair.
- **Mark website image unmatched**: record that no source match was found.
- **Reset decision**: return the item to pending review.
- **Next pending**: move to the next item that still needs a decision.
- **Replace website file with confirmed original**: replace the content of the selected website file after a confirmation prompt.
- **Save mapping log**: write the current review decisions.

Only manually confirmed pairs appear in the **CONFIRMED MAPPINGS** section as simple legacy-to-original filename lines. Pending suggestions are clearly separated and must not be treated as approved mappings.

## Replacing website image content

Replacement is optional and must be explicitly confirmed for each item. The website filename and extension are preserved so existing code references continue to resolve.

Before replacement, the original website file is copied into:

`.jihanki-reconciler-backups/`

When the website and iPhone files use the same image format, the original file bytes are copied. When formats differ, Pillow converts the iPhone image to the website file's existing format. The iPhone backup is never changed.

Supported replacement target formats: JPG/JPEG, PNG, WebP, TIFF and BMP. GIF and HEIC/HEIF website targets are not replaceable in this version. HEIC/HEIF source images can be read only when Pillow has an appropriate HEIF plugin installed.

## Matching

The first version uses perceptual hash (pHash) and difference hash (dHash). These methods work well for common resizing, recompression, and format changes. Similar-looking photos can still produce close hashes, so candidate ranking is a retrieval aid rather than proof of identity.

Up to five candidates are shown. The app flags close alternatives and cases where multiple website files point to the same best original as **AMBIGUOUS**. Such cases appear first in the review list. Hash distances are displayed for context.

## Supported formats

Images: JPEG, PNG, WebP, TIFF, BMP, GIF (first frame), HEIC/HEIF when Pillow's optional HEIF plugin is installed.

Videos are not scanned in this version.

## Output files

- `jihanki_image_matches.txt` — confirmed mappings, pending suggestions, unmatched files, and an audit of content replacements.
- `jihanki_image_review_session.json` — autosaved progress for resuming review.
- `.jihanki-reconciler-backups/` — original website assets preserved before an image-content replacement.

Source media is never silently overwritten. Every image replacement requires a per-file confirmation and retains a recoverable copy of the previous website asset.
