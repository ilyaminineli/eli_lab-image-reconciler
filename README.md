# JIHANKI Image Reconciler

A local, non-destructive desktop utility for matching website media against an iPhone photo/video backup.

## What it does

1. Select a **site assets folder** (legacy filenames, compressed/resized copies).
2. Select an **iPhone backup folder** (the scanner includes all nested subfolders).
3. Scan image files recursively and compute perceptual hashes.
4. Rank likely source matches for each site asset.
5. Write a plain-text mapping log, for example:

```text
taki_photos (22).png - 8.8.26.15.21.JPEG
```

The app does not rename, move, delete, or edit source files. Ambiguous matches are reported for manual review rather than silently treated as certain.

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

## Matching

The first version uses perceptual hash (pHash) plus difference hash (dHash), with normalized image dimensions before hashing. This is suitable for common resizing, recompression, and format changes. A low hash distance is a candidate signal, not a guarantee of identity. The report includes the distance and confidence band so results can be reviewed.

- **High**: strong visual match candidate.
- **Review**: plausible candidate that should be checked.
- **No match**: no candidate within the configured threshold.

The application can be run repeatedly; each run writes a new report in the selected site folder unless a custom report path is chosen.

## Supported formats

Images: JPEG, PNG, WebP, TIFF, BMP, GIF (first frame), HEIC/HEIF when Pillow's optional HEIF plugin is installed.

Videos are not scanned in this first version. Video-frame matching can be added separately.

## Safety and privacy

All processing is local. The tool does not upload media or call external services. It reads files and writes only the mapping report. It does not modify source media.

## Output format

The plain text report intentionally uses the simple legacy-to-canonical format requested for manual refactoring. It also records unmatched items and a short scan summary in a separate report section.
