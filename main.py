from __future__ import annotations

import os
import threading
import queue
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageOps, UnidentifiedImageError
import imagehash


APP_TITLE = "JIHANKI Image Reconciler"
IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff",
    ".bmp", ".gif", ".heic", ".heif"
}
DEFAULT_THRESHOLD = 12
HIGH_THRESHOLD = 6


@dataclass
class ImageRecord:
    path: Path
    phash: object
    dhash: object


@dataclass
class Match:
    site: Path
    backup: Optional[Path]
    phash_distance: Optional[int]
    dhash_distance: Optional[int]
    confidence: str


def iter_images(root: Path):
    """Yield image files recursively, ignoring hidden/system directories."""
    skip_dirs = {".git", "__pycache__", ".venv", "venv", "node_modules"}
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(
            d for d in dirs
            if d not in skip_dirs and not d.startswith(".")
        )
        for filename in sorted(files):
            path = Path(current) / filename
            if path.suffix.lower() in IMAGE_EXTENSIONS:
                yield path


def make_hashes(path: Path):
    """Load, orient and hash an image. Animated images use their first frame."""
    with Image.open(path) as source:
        source.seek(0)
        image = ImageOps.exif_transpose(source).convert("RGB")
        # Normalize extreme aspect ratios without changing source files.
        image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        return imagehash.phash(image), imagehash.dhash(image)


def index_folder(root: Path, progress_cb=None):
    records: list[ImageRecord] = []
    failures: list[tuple[Path, str]] = []
    paths = list(iter_images(root))
    total = len(paths)

    for index, path in enumerate(paths, 1):
        try:
            phash, dhash = make_hashes(path)
            records.append(ImageRecord(path, phash, dhash))
        except (OSError, UnidentifiedImageError, ValueError) as exc:
            failures.append((path, str(exc)))
        except Exception as exc:
            failures.append((path, f"{type(exc).__name__}: {exc}"))
        if progress_cb:
            progress_cb(index, total, path.name)

    return records, failures, total


def relative_name(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.name


def find_match(site_record: ImageRecord, backup_records: list[ImageRecord],
               threshold: int) -> Match:
    best = None
    best_score = None

    for candidate in backup_records:
        pd = int(site_record.phash - candidate.phash)
        dd = int(site_record.dhash - candidate.dhash)
        # pHash has more influence; dHash helps break near-ties.
        score = pd * 2 + dd
        if best_score is None or score < best_score:
            best_score = score
            best = (candidate, pd, dd)

    if best is None:
        return Match(site_record.path, None, None, None, "NO MATCH")

    candidate, pd, dd = best
    if pd <= HIGH_THRESHOLD and dd <= HIGH_THRESHOLD:
        confidence = "HIGH"
    elif pd <= threshold and dd <= threshold + 4:
        confidence = "REVIEW"
    else:
        return Match(site_record.path, None, pd, dd, "NO MATCH")

    return Match(site_record.path, candidate.path, pd, dd, confidence)


class ReconcilerApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("780x560")
        self.root.minsize(680, 500)

        self.site_dir = tk.StringVar()
        self.backup_dir = tk.StringVar()
        self.threshold = tk.IntVar(value=DEFAULT_THRESHOLD)
        self.status = tk.StringVar(value="Choose the two folders to begin.")
        self.events: queue.Queue = queue.Queue()
        self.worker: Optional[threading.Thread] = None

        self._build_ui()
        self.root.after(100, self._poll_events)

    def _build_ui(self):
        outer = ttk.Frame(self.root, padding=18)
        outer.pack(fill="both", expand=True)

        ttk.Label(outer, text=APP_TITLE, font=("Segoe UI", 19, "bold")).pack(anchor="w")
        ttk.Label(
            outer,
            text="Find original iPhone photos behind legacy website assets.",
            foreground="#666666"
        ).pack(anchor="w", pady=(2, 18))

        self._folder_row(outer, "Website assets folder", self.site_dir)
        self._folder_row(outer, "iPhone backup folder", self.backup_dir)

        options = ttk.LabelFrame(outer, text="Matching", padding=12)
        options.pack(fill="x", pady=(14, 12))
        ttk.Label(options, text="Maximum pHash distance:").pack(side="left")
        ttk.Spinbox(
            options, from_=0, to=32, width=5, textvariable=self.threshold
        ).pack(side="left", padx=(8, 12))
        ttk.Label(
            options,
            text="Lower is stricter. Start with 12; review candidates before refactoring.",
            foreground="#666666"
        ).pack(side="left")

        safety = ttk.LabelFrame(outer, text="Safety", padding=12)
        safety.pack(fill="x")
        ttk.Label(
            safety,
            text=(
                "Read-only scan. Nothing is renamed, moved, deleted, or uploaded. "
                "The report is written to the website assets folder."
            ),
            wraplength=700
        ).pack(anchor="w")

        actions = ttk.Frame(outer)
        actions.pack(fill="x", pady=(18, 10))
        self.run_button = ttk.Button(actions, text="Scan and generate mapping log", command=self.start)
        self.run_button.pack(side="left")
        self.open_button = ttk.Button(actions, text="Open report folder", command=self.open_report_folder)
        self.open_button.pack(side="left", padx=8)

        self.progress = ttk.Progressbar(outer, mode="determinate")
        self.progress.pack(fill="x", pady=(8, 4))
        ttk.Label(outer, textvariable=self.status, wraplength=730).pack(anchor="w", pady=(4, 0))

        log_frame = ttk.LabelFrame(outer, text="Scan activity", padding=8)
        log_frame.pack(fill="both", expand=True, pady=(12, 0))
        self.log = tk.Text(log_frame, height=10, wrap="word", state="disabled", font=("Consolas", 9))
        scrollbar = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=scrollbar.set)
        self.log.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    def _folder_row(self, parent, label, variable):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=5)
        ttk.Label(row, text=label, width=23).pack(side="left")
        ttk.Entry(row, textvariable=variable).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Browse…", command=lambda: self._choose_folder(variable)).pack(side="left", padx=(8, 0))

    def _choose_folder(self, variable):
        selected = filedialog.askdirectory()
        if selected:
            variable.set(selected)

    def _append_log(self, line: str):
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def start(self):
        site_text = self.site_dir.get().strip()
        backup_text = self.backup_dir.get().strip()
        if not site_text or not backup_text:
            messagebox.showwarning(APP_TITLE, "Select both folders first.")
            return

        site = Path(site_text).expanduser().resolve()
        backup = Path(backup_text).expanduser().resolve()
        if not site.is_dir() or not backup.is_dir():
            messagebox.showerror(APP_TITLE, "Both selected paths must be existing folders.")
            return
        if site == backup or site in backup.parents or backup in site.parents:
            messagebox.showerror(
                APP_TITLE,
                "Choose separate folders that do not contain one another. "
                "This avoids indexing the same files in both collections."
            )
            return

        self.run_button.configure(state="disabled")
        self.progress.configure(value=0, maximum=100)
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.status.set("Starting scan…")
        self.worker = threading.Thread(
            target=self._run_scan,
            args=(site, backup, max(0, min(32, self.threshold.get()))),
            daemon=True
        )
        self.worker.start()

    def _run_scan(self, site: Path, backup: Path, threshold: int):
        def site_progress(current, total, name):
            self.events.put(("progress", "site", current, total, name))

        def backup_progress(current, total, name):
            self.events.put(("progress", "backup", current, total, name))

        try:
            self.events.put(("status", "Indexing website assets…"))
            site_records, site_failures, site_total = index_folder(site, site_progress)
            self.events.put(("status", "Indexing iPhone backup (including subfolders)…"))
            backup_records, backup_failures, backup_total = index_folder(backup, backup_progress)

            if not site_records:
                raise RuntimeError("No readable images were found in the website assets folder.")
            if not backup_records:
                raise RuntimeError("No readable images were found in the iPhone backup folder.")

            matches = []
            for index, record in enumerate(site_records, 1):
                matches.append(find_match(record, backup_records, threshold))
                self.events.put(("match_progress", index, len(site_records), record.path.name))

            report = site / "jihanki_image_matches.txt"
            lines = [
                "JIHANKI IMAGE RECONCILER",
                "=" * 72,
                f"Website assets: {site}",
                f"iPhone backup:  {backup}",
                f"Website images indexed: {len(site_records)} / {site_total}",
                f"Backup images indexed:  {len(backup_records)} / {backup_total}",
                f"Hash threshold: {threshold}",
                "",
                "MATCHES (legacy website filename - original backup filename)",
                "-" * 72,
            ]

            matched_count = 0
            high_count = 0
            review_count = 0
            for match in matches:
                if match.backup:
                    matched_count += 1
                    high_count += match.confidence == "HIGH"
                    review_count += match.confidence == "REVIEW"
                    old_name = relative_name(match.site, site)
                    new_name = relative_name(match.backup, backup)
                    lines.append(f"{old_name} - {new_name}")
                    lines.append(
                        f"    [{match.confidence}] pHash distance={match.phash_distance}, "
                        f"dHash distance={match.dhash_distance}"
                    )

            lines.extend([
                "",
                "UNMATCHED WEBSITE ASSETS",
                "-" * 72,
            ])
            for match in matches:
                if not match.backup:
                    lines.append(relative_name(match.site, site))

            lines.extend([
                "",
                "UNREADABLE FILES",
                "-" * 72,
            ])
            for path, error in site_failures:
                lines.append(f"SITE  {relative_name(path, site)} :: {error}")
            for path, error in backup_failures:
                lines.append(f"BACKUP {relative_name(path, backup)} :: {error}")

            lines.extend([
                "",
                "SUMMARY",
                "-" * 72,
                f"Website files scanned: {site_total}",
                f"Backup files scanned: {backup_total}",
                f"Readable site images: {len(site_records)}",
                f"Readable backup images: {len(backup_records)}",
                f"Matched: {matched_count} (HIGH: {high_count}; REVIEW: {review_count})",
                f"Unmatched: {sum(1 for m in matches if not m.backup)}",
                f"Unreadable: {len(site_failures) + len(backup_failures)}",
                "",
                "NOTE: Hash matches are candidates. Visually verify REVIEW results before refactoring.",
            ])
            report.write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.events.put(("done", str(report), matched_count, high_count, review_count,
                             len(matches) - matched_count, site_total, backup_total))
        except Exception as exc:
            self.events.put(("error", f"{type(exc).__name__}: {exc}"))

    def _poll_events(self):
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "status":
                    self.status.set(event[1])
                    self._append_log(event[1])
                elif kind == "progress":
                    _, stage, current, total, name = event
                    if total:
                        self.progress.configure(value=(current / total) * 100)
                    self.status.set(f"{stage.title()}: {current}/{total} — {name}")
                elif kind == "match_progress":
                    _, current, total, name = event
                    self.progress.configure(value=(current / total) * 100)
                    self.status.set(f"Matching: {current}/{total} — {name}")
                elif kind == "done":
                    _, report, matched, high, review, unmatched, site_total, backup_total = event
                    self.status.set(f"Complete. {matched} matches; {unmatched} unmatched.")
                    self._append_log(f"Report written: {report}")
                    self._append_log(f"Matches: {matched} (HIGH {high}, REVIEW {review}); unmatched: {unmatched}")
                    self.run_button.configure(state="normal")
                    messagebox.showinfo(
                        APP_TITLE,
                        f"Scan complete.\n\nMatches: {matched}\nHigh confidence: {high}\nNeeds review: {review}\nUnmatched: {unmatched}\n\nReport:\n{report}"
                    )
                elif kind == "error":
                    self.status.set("Scan stopped due to an error.")
                    self._append_log(event[1])
                    self.run_button.configure(state="normal")
                    messagebox.showerror(APP_TITLE, event[1])
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    def open_report_folder(self):
        site = self.site_dir.get().strip()
        if not site or not Path(site).is_dir():
            messagebox.showinfo(APP_TITLE, "Choose a website assets folder first.")
            return
        os.startfile(site)


def main():
    root = tk.Tk()
    try:
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
    except Exception:
        pass
    ReconcilerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
