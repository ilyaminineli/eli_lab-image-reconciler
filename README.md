# JIHANKI Image Reconciler

A local, non-destructive desktop utility for matching website media against an iPhone photo backup.

## What it does

1. Select a website-assets folder and an iPhone backup folder.
2. Scan both recursively and rank visually similar source images.
3. Review candidate thumbnails side by side.
4. Batch-migrate matched website assets to canonical iPhone-based filenames.
5. Generate a plain-text mapping log and a JSON manifest for a separate code-reference migration.

## Example migration

Before:

```text
taki_photos (67).png
```

Matched iPhone original:

```text
11.8.26.20.03-5.JPEG
```

After:

```text
11.8.26.20.03-5.png
```

The source image is converted to PNG because the existing website asset used PNG. The old website file is archived under `.jihanki-reconciler-backups/` and removed from the active media tree. The iPhone backup is never modified.

**Important:** this operation changes filenames but does not update HTML/CSS/JS/JSON code references. Use the generated manifest in a separate repository-wide code-reference migration step afterwards.

## Requirements and run

Python 3.10+, Pillow, ImageHash, pillow-heif, and tkinter.

```powershell
py -m pip install -r requirements.txt
py main.py
```

## Batch migration

The checklist preselects all un-migrated matches with an in-range candidate (HIGH, AMBIGUOUS, and REVIEW), plus manually confirmed candidates. You may deselect individual rows.

It shows the old website filename, proposed new website filename, iPhone source filename, match category, and hash distances. Preflight checks exclude destination-name collisions; an existing canonical destination is never overwritten silently.

For each selected pair, the tool:
1. Converts/copies the matched iPhone original to the website asset's existing format.
2. Creates a new file using the iPhone original's basename and the old website extension.
3. Archives the previous website file under `.jihanki-reconciler-backups/`.
4. Removes the old filename from the active website media tree.
5. Autosaves migration state and updates the reports.

Example: `original.JPEG` becomes `original.png` when replacing a PNG website asset.

## Output files

- `jihanki_image_matches.txt` — basename-only legacy-to-new filename mappings.
- `jihanki_image_matches.json` — exact old and new relative paths, source paths, match data, and migration status; intended for the later code-reference refactor.
- `jihanki_image_review_session.json` — autosaved review and migration state.
- `.jihanki-reconciler-backups/` — archived legacy website assets.
- `jihanki_batch_replacement_errors.txt` — batch errors when present.

Code references are intentionally not changed here. That is the next, separate migration step.
