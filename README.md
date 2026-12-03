# JIHANKI Image Reconciler

A local, non-destructive desktop utility for matching website media against an iPhone photo backup.

## What it does

1. Select a **site assets folder** containing legacy website filenames and compressed/resized copies.
2. Select an **iPhone backup folder**. The scanner includes all nested subfolders.
3. Recursively index supported images and compute perceptual hashes.
4. Rank up to five likely originals for every website image.
5. Open a **visual review window** with website and backup thumbnails side by side.
6. Confirm the correct candidate, mark an item unmatched, or leave it pending.
7. Save a plain-text mapping log for manual code refactoring.

Example confirmed mapping:

\`\`\`text
taki_photos (22).png - 8.8.26.15.21.JPEG
\`\`\`

The tool does not rename, move, delete, or edit source media. All processing is local; no files are uploaded.

## Requirements

- Python 3.10+
- Pillow
- ImageHash
- tkinter (included with most standard Windows Python installations)

Install dependencies:

\`\`\`powershell
py -m pip install -r requirements.txt
\`\`\`

Run:

\`\`\`powershell
py main.py
\`\`\`

## Visual review

The review window groups the most ambiguous suggestions first. Select a website asset on the left, then select a ranked iPhone-backup candidate in the middle. The two thumbnails appear side by side on the right.

- **Confirm selected candidate**: approve the currently selected pair.
- **Mark website image unmatched**: record that no source match was found.
- **Reset decision**: return the item to pending review.
- **Next pending**: move to the next item that still needs a decision.
- **Save mapping log**: write the current review decisions.

Only manually confirmed pairs appear in the **CONFIRMED MAPPINGS** section as simple legacy-to-original filename lines. Pending suggestions are clearly separated and must not be treated as approved mappings.

## Matching

The first version uses perceptual hash (pHash) and difference hash (dHash). These methods work well for common resizing, recompression, and format changes. Similar-looking photos can still produce close hashes, so candidate ranking is a retrieval aid rather than proof of identity.

Up to five candidates are shown. The app flags close alternatives and cases where multiple website files point to the same best original as **AMBIGUOUS**. Such cases appear first in the review list. Hash distances are displayed for context.

## Supported formats

Images: JPEG, PNG, WebP, TIFF, BMP, GIF (first frame), HEIC/HEIF when Pillow's optional HEIF plugin is installed.

Videos are not scanned in this version.

## Output

The report is saved as **jihanki_image_matches.txt** in the selected website-assets folder. For duplicate filenames, the report uses relative paths to disambiguate them. Source media is never modified.
