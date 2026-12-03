from __future__ import annotations
import os, json, queue, shutil, tempfile, threading
from datetime import datetime
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from PIL import Image, ImageOps, ImageTk, UnidentifiedImageError
import imagehash

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

APP_TITLE = "JIHANKI Image Reconciler"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".gif", ".heic", ".heif"}
DEFAULT_THRESHOLD = 12
HIGH_THRESHOLD = 6
MAX_CANDIDATES = 5
SESSION_FILENAME = "jihanki_image_review_session.json"
REPLACEMENT_BACKUP_DIR = ".jihanki-reconciler-backups"
TARGET_FORMATS = {
    ".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP",
    ".tif": "TIFF", ".tiff": "TIFF", ".bmp": "BMP",
}
THUMBNAIL_SIZE = (300, 300)

@dataclass
class ImageRecord:
    path: Path
    phash: object
    dhash: object

@dataclass
class Candidate:
    record: ImageRecord
    phash_distance: int
    dhash_distance: int
    score: int
    in_range: bool

@dataclass
class ReviewItem:
    site: ImageRecord
    candidates: list[Candidate] = field(default_factory=list)
    suggestion: str = "NO MATCH"
    decision: str = "pending"
    selected_index: int = 0
    decision_candidate_index: Optional[int] = None
    replacement_backup: Optional[Path] = None


def iter_images(root: Path):
    """Yield supported image files recursively, ignoring common tool folders."""
    skip_dirs = {".git", "__pycache__", ".venv", "venv", "node_modules",
                 REPLACEMENT_BACKUP_DIR}
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in skip_dirs and not d.startswith("."))
        for filename in sorted(files):
            path = Path(current) / filename
            if path.suffix.lower() in IMAGE_EXTENSIONS:
                yield path


def make_hashes(path: Path):
    """Load, orient and hash an image. Animated images use their first frame."""
    with Image.open(path) as source:
        source.seek(0)
        image = ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        return imagehash.phash(image), imagehash.dhash(image)


def index_folder(root: Path, progress_cb=None):
    records, failures = [], []
    paths = list(iter_images(root))
    for index, path in enumerate(paths, 1):
        try:
            records.append(ImageRecord(path, *make_hashes(path)))
        except (OSError, UnidentifiedImageError, ValueError) as exc:
            failures.append((path, str(exc)))
        except Exception as exc:
            failures.append((path, f"{type(exc).__name__}: {exc}"))
        if progress_cb:
            progress_cb(index, len(paths), path.name)
    return records, failures, len(paths)


def relative_name(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.name


def display_names(paths: list[Path], root: Path) -> dict[Path, str]:
    # Keep root-level names short; include subfolder paths to disambiguate backup files.
    return {
        path: path.name if path.parent == root else relative_name(path, root)
        for path in set(paths)
    }


def rank_candidates(site_record: ImageRecord, backup_records: list[ImageRecord],
                    threshold: int, limit: int = MAX_CANDIDATES) -> list[Candidate]:
    ranked = []
    for record in backup_records:
        pd = int(site_record.phash - record.phash)
        dd = int(site_record.dhash - record.dhash)
        ranked.append(Candidate(record, pd, dd, pd * 2 + dd,
                                pd <= threshold and dd <= threshold + 4))
    ranked.sort(key=lambda item: (item.score, item.phash_distance, item.dhash_distance))
    return ranked[:limit]


def build_review_items(site_records: list[ImageRecord], backup_records: list[ImageRecord],
                       threshold: int) -> list[ReviewItem]:
    items = []
    for site_record in site_records:
        candidates = rank_candidates(site_record, backup_records, threshold)
        in_range = [candidate for candidate in candidates if candidate.in_range]
        if not in_range:
            suggestion = "NO MATCH"
        elif len(in_range) > 1 and (in_range[1].score - in_range[0].score) <= 5:
            suggestion = "AMBIGUOUS"
        elif in_range[0].phash_distance <= HIGH_THRESHOLD and in_range[0].dhash_distance <= HIGH_THRESHOLD:
            suggestion = "HIGH"
        else:
            suggestion = "REVIEW"
        items.append(ReviewItem(site_record, candidates, suggestion))

    best_paths = []
    for item in items:
        valid = [candidate for candidate in item.candidates if candidate.in_range]
        if valid:
            best_paths.append(valid[0].record.path)
    collisions = {path for path, count in Counter(best_paths).items() if count > 1}
    for item in items:
        valid = [candidate for candidate in item.candidates if candidate.in_range]
        if valid and valid[0].record.path in collisions:
            item.suggestion = "AMBIGUOUS"
    priority = {"AMBIGUOUS": 0, "REVIEW": 1, "HIGH": 2, "NO MATCH": 3}
    items.sort(key=lambda item: (priority[item.suggestion], str(item.site.path).casefold()))
    return items


def write_report(site_root: Path, backup_root: Path, items: list[ReviewItem],
                 site_failures, backup_failures, site_total: int,
                 backup_total: int, threshold: int) -> Path:
    report = site_root / "jihanki_image_matches.txt"
    site_labels = display_names([item.site.path for item in items], site_root)
    backup_paths = [candidate.record.path for item in items for candidate in item.candidates]
    backup_labels = display_names(backup_paths, backup_root)
    confirmed = [item for item in items if item.decision == "confirmed"
                 and item.decision_candidate_index is not None]
    pending = [item for item in items if item.decision == "pending"]
    unmatched = [item for item in items if item.decision == "unmatched"]
    no_candidate = [item for item in pending if item.suggestion == "NO MATCH"]

    lines = [
        "JIHANKI IMAGE RECONCILER", "=" * 72,
        f"Website assets: {site_root}", f"iPhone backup:  {backup_root}",
        f"Website images scanned: {site_total}", f"Backup images scanned:  {backup_total}",
        f"pHash threshold: {threshold}", "",
        "CONFIRMED MAPPINGS (legacy website file - original backup file)", "-" * 72,
    ]
    for item in confirmed:
        candidate = item.candidates[item.decision_candidate_index]
        lines.append(f"{site_labels[item.site.path]} - {backup_labels[candidate.record.path]}")

    lines.extend(["", "PENDING REVIEW (suggestions only; not confirmed)", "-" * 72])
    for item in pending:
        if item.candidates:
            candidate = item.candidates[item.selected_index]
            backup_name = backup_labels[candidate.record.path]
            lines.append(f"{site_labels[item.site.path]} - {backup_name} "
                         f"[{item.suggestion}; pHash={candidate.phash_distance}; "
                         f"dHash={candidate.dhash_distance}]")
        else:
            lines.append(f"{site_labels[item.site.path]} - [NO CANDIDATES]")

    lines.extend(["", "MARKED UNMATCHED", "-" * 72])
    lines.extend(site_labels[item.site.path] for item in unmatched)
    lines.extend(["", "NO IN-RANGE CANDIDATE", "-" * 72])
    lines.extend(site_labels[item.site.path] for item in no_candidate)
    lines.extend(["", "UNREADABLE FILES", "-" * 72])
    for path, error in site_failures:
        lines.append(f"SITE  {relative_name(path, site_root)} :: {error}")
    for path, error in backup_failures:
        lines.append(f"BACKUP {relative_name(path, backup_root)} :: {error}")

    lines.extend([
        "", "SUMMARY", "-" * 72,
        f"Confirmed mappings: {len(confirmed)}",
        f"Pending review: {len(pending)}",
        f"Marked unmatched: {len(unmatched)}",
        f"Suggested HIGH: {sum(item.suggestion == 'HIGH' for item in items)}",
        f"Suggested AMBIGUOUS: {sum(item.suggestion == 'AMBIGUOUS' for item in items)}",
        f"Suggested REVIEW: {sum(item.suggestion == 'REVIEW' for item in items)}",
        f"Suggested NO MATCH: {len(no_candidate)}",
        f"Unreadable files: {len(site_failures) + len(backup_failures)}",
        "", "Only CONFIRMED MAPPINGS should be used as approved filename replacements.",
        "Review suggestions are not confirmed matches.",
    ])
    replaced = [item for item in confirmed if item.replacement_backup]
    lines.extend(["", "WEBSITE CONTENT REPLACEMENTS", "-" * 72])
    for item in replaced:
        candidate = item.candidates[item.decision_candidate_index]
        lines.append(
            f"{site_labels[item.site.path]} <= {backup_labels[candidate.record.path]}"
        )
        lines.append(f"    Previous website file backup: {relative_name(item.replacement_backup, site_root)}")

    lines.extend(["", "REVIEW SESSION", "-" * 72,
                  f"Resume file: {SESSION_FILENAME}",
                  "Review decisions are auto-saved as you work."])
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report




def session_path_for(site_root: Path) -> Path:
    return site_root / SESSION_FILENAME


def save_review_session(site_root: Path, backup_root: Path, items: list[ReviewItem],
                        site_failures, backup_failures, site_total: int,
                        backup_total: int, threshold: int) -> Path:
    """Atomically persist candidate lists and human decisions for later resuming."""
    payload = {
        "version": 1,
        "site_root": str(site_root.resolve()),
        "backup_root": str(backup_root.resolve()),
        "site_total": site_total,
        "backup_total": backup_total,
        "threshold": threshold,
        "site_failures": [{"path": str(path), "error": error} for path, error in site_failures],
        "backup_failures": [{"path": str(path), "error": error} for path, error in backup_failures],
        "items": [
            {
                "site_path": str(item.site.path),
                "suggestion": item.suggestion,
                "decision": item.decision,
                "selected_index": item.selected_index,
                "decision_candidate_index": item.decision_candidate_index,
                "replacement_backup": str(item.replacement_backup) if item.replacement_backup else None,
                "candidates": [
                    {
                        "path": str(candidate.record.path),
                        "phash_distance": candidate.phash_distance,
                        "dhash_distance": candidate.dhash_distance,
                        "score": candidate.score,
                        "in_range": candidate.in_range,
                    }
                    for candidate in item.candidates
                ],
            }
            for item in items
        ],
    }
    site_root.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", newline="\n",
            dir=site_root, prefix=".jihanki-session-", suffix=".tmp", delete=False
        ) as stream:
            temp_path = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temp_path, session_path_for(site_root))
    finally:
        if temp_path and temp_path.exists():
            temp_path.unlink(missing_ok=True)
    return session_path_for(site_root)


def load_review_session(site_root: Path, backup_root: Path):
    """Load a compatible saved review session. Raises ValueError for invalid sessions."""
    path = session_path_for(site_root)
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != 1:
        raise ValueError("This review session uses an unsupported version.")
    if Path(data.get("site_root", "")).resolve() != site_root.resolve():
        raise ValueError("The saved session belongs to a different website-assets folder.")
    if Path(data.get("backup_root", "")).resolve() != backup_root.resolve():
        raise ValueError("The saved session belongs to a different iPhone backup folder.")

    def checked_path(value: str, root: Path) -> Path:
        candidate_path = Path(value).resolve()
        try:
            candidate_path.relative_to(root.resolve())
        except ValueError as exc:
            raise ValueError(f"Saved session contains a path outside its selected folder: {value}") from exc
        return candidate_path

    site_failures = [
        (checked_path(entry["path"], site_root), entry["error"])
        for entry in data.get("site_failures", [])
    ]
    backup_failures = [
        (checked_path(entry["path"], backup_root), entry["error"])
        for entry in data.get("backup_failures", [])
    ]
    items = []
    for entry in data.get("items", []):
        site_file = checked_path(entry["site_path"], site_root)
        site_record = ImageRecord(site_file, None, None)
        candidates = []
        for candidate_data in entry.get("candidates", []):
            candidate_file = checked_path(candidate_data["path"], backup_root)
            candidate_record = ImageRecord(candidate_file, None, None)
            candidates.append(Candidate(
                candidate_record,
                int(candidate_data["phash_distance"]),
                int(candidate_data["dhash_distance"]),
                int(candidate_data["score"]),
                bool(candidate_data["in_range"]),
            ))
        decision = entry.get("decision", "pending")
        if decision not in {"pending", "confirmed", "unmatched"}:
            decision = "pending"
        selected = int(entry.get("selected_index", 0))
        if candidates:
            selected = max(0, min(selected, len(candidates) - 1))
        else:
            selected = 0
        confirmed_index = entry.get("decision_candidate_index")
        if confirmed_index is not None:
            confirmed_index = int(confirmed_index)
            if confirmed_index < 0 or confirmed_index >= len(candidates):
                confirmed_index = None
                decision = "pending"
        replacement_backup = entry.get("replacement_backup")
        if replacement_backup:
            replacement_backup = checked_path(replacement_backup, site_root)
        items.append(ReviewItem(
            site=site_record,
            candidates=candidates,
            suggestion=entry.get("suggestion", "NO MATCH"),
            decision=decision,
            selected_index=selected,
            decision_candidate_index=confirmed_index,
            replacement_backup=replacement_backup,
        ))
    return {
        "items": items,
        "site_failures": site_failures,
        "backup_failures": backup_failures,
        "site_total": int(data.get("site_total", len(items))),
        "backup_total": int(data.get("backup_total", 0)),
        "threshold": int(data.get("threshold", DEFAULT_THRESHOLD)),
    }


def replace_site_image(site_path: Path, backup_path: Path,
                       site_root: Path, backup_root: Path) -> Path:
    """Replace a website asset's image content, preserving its filename and extension.

    A copy of the previous website asset is saved under
    .jihanki-reconciler-backups before any replacement is attempted.
    """
    site_path = site_path.resolve()
    backup_path = backup_path.resolve()
    site_root = site_root.resolve()
    backup_root = backup_root.resolve()
    try:
        site_path.relative_to(site_root)
        backup_path.relative_to(backup_root)
    except ValueError as exc:
        raise ValueError("The selected files are not inside the chosen source folders.") from exc
    if not site_path.is_file() or not backup_path.is_file():
        raise FileNotFoundError("The website asset or selected iPhone original no longer exists.")
    target_format = TARGET_FORMATS.get(site_path.suffix.lower())
    if target_format is None:
        raise ValueError(
            f"Replacing {site_path.suffix or 'extensionless'} website assets is not supported. "
            "Supported target formats: JPG, PNG, WebP, TIFF and BMP."
        )

    backup_relative = site_path.relative_to(site_root)
    backup_folder = site_root / REPLACEMENT_BACKUP_DIR / backup_relative.parent
    backup_folder.mkdir(parents=True, exist_ok=True)
    saved_original = backup_folder / backup_relative.name
    if saved_original.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        saved_original = backup_folder / f"{backup_relative.stem}.before-{stamp}{backup_relative.suffix}"
        counter = 2
        while saved_original.exists():
            saved_original = backup_folder / (
                f"{backup_relative.stem}.before-{stamp}-{counter}{backup_relative.suffix}"
            )
            counter += 1

    temp_path = None
    try:
        # Preserve the old site file before creating replacement bytes.
        shutil.copy2(site_path, saved_original)

        with tempfile.NamedTemporaryFile(
            "wb", dir=site_path.parent, prefix=".jihanki-replacement-",
            suffix=site_path.suffix, delete=False
        ) as temp_file:
            temp_path = Path(temp_file.name)

        with Image.open(backup_path) as source:
            source.seek(0)
            oriented = ImageOps.exif_transpose(source).copy()
            source_format = source.format
            source_info = dict(source.info)

            if source_format == target_format:
                # Exact format match: preserve the iPhone original byte-for-byte.
                shutil.copy2(backup_path, temp_path)
            else:
                image = oriented
                save_options = {}
                icc_profile = source_info.get("icc_profile")
                if icc_profile and target_format in {"JPEG", "PNG", "WEBP", "TIFF"}:
                    save_options["icc_profile"] = icc_profile
                if target_format in {"JPEG", "PNG", "WEBP", "TIFF"}:
                    # Pixels were normalized via exif_transpose; reset the orientation
                    # tag so viewers do not rotate the converted image a second time.
                    exif_data = source.getexif()
                    if exif_data:
                        exif_data[274] = 1
                        save_options["exif"] = exif_data.tobytes()

                if target_format == "JPEG":
                    if image.mode in {"RGBA", "LA"} or (image.mode == "P" and "transparency" in image.info):
                        rgba = image.convert("RGBA")
                        background = Image.new("RGB", rgba.size, (255, 255, 255))
                        background.paste(rgba, mask=rgba.getchannel("A"))
                        image = background
                    else:
                        image = image.convert("RGB")
                    save_options.update({"quality": 95, "optimize": True})
                elif target_format == "PNG":
                    if image.mode not in {"RGB", "RGBA", "L", "LA", "I", "I;16"}:
                        image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
                    save_options["optimize"] = True
                elif target_format == "WEBP":
                    if image.mode not in {"RGB", "RGBA"}:
                        image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
                    save_options.update({"quality": 95, "method": 6})
                elif target_format == "TIFF":
                    save_options["compression"] = "tiff_lzw"
                elif target_format == "BMP":
                    image = image.convert("RGB")
                image.save(temp_path, format=target_format, **save_options)

        os.replace(temp_path, site_path)
        temp_path = None
    except Exception:
        # If the conversion/copy failed, restore the pre-operation file from its backup.
        if saved_original.exists():
            restore_temp = None
            try:
                with tempfile.NamedTemporaryFile(
                    "wb", dir=site_path.parent, prefix=".jihanki-restore-",
                    suffix=site_path.suffix, delete=False
                ) as stream:
                    restore_temp = Path(stream.name)
                shutil.copy2(saved_original, restore_temp)
                os.replace(restore_temp, site_path)
            finally:
                if restore_temp and restore_temp.exists():
                    restore_temp.unlink(missing_ok=True)
        raise
    finally:
        if temp_path and temp_path.exists():
            temp_path.unlink(missing_ok=True)

    return saved_original


class PreviewPanel(ttk.LabelFrame):
    def __init__(self, parent, title: str):
        super().__init__(parent, text=title, padding=8)
        self.image_label = ttk.Label(self, text="Select an image", anchor="center")
        self.image_label.pack(fill="both", expand=True)
        self.path_label = ttk.Label(self, text="", wraplength=300)
        self.path_label.pack(fill="x", pady=(6, 0))
        self.photo_ref = None

    def show_image(self, path: Optional[Path]):
        if path is None:
            self.photo_ref = None
            self.image_label.configure(image="", text="No image selected")
            self.path_label.configure(text="")
            return
        try:
            with Image.open(path) as source:
                source.seek(0)
                image = ImageOps.exif_transpose(source).convert("RGB")
                image.thumbnail(THUMBNAIL_SIZE, Image.Resampling.LANCZOS)
                self.photo_ref = ImageTk.PhotoImage(image)
            self.image_label.configure(image=self.photo_ref, text="")
            self.path_label.configure(text=str(path))
        except Exception as exc:
            self.photo_ref = None
            self.image_label.configure(image="", text=f"Preview unavailable\n{exc}")
            self.path_label.configure(text=str(path))


class ReviewWindow:
    def __init__(self, parent: tk.Tk, site_root: Path, backup_root: Path,
                 items: list[ReviewItem], site_failures, backup_failures,
                 site_total: int, backup_total: int, threshold: int):
        self.site_root, self.backup_root, self.items = site_root, backup_root, items
        self.site_failures, self.backup_failures = site_failures, backup_failures
        self.site_total, self.backup_total, self.threshold = site_total, backup_total, threshold
        self.site_labels = display_names([item.site.path for item in items], site_root)
        candidate_paths = [candidate.record.path for item in items for candidate in item.candidates]
        self.backup_labels = display_names(candidate_paths, backup_root)
        self.active_item_index: Optional[int] = None
        self.dirty = False
        self.session_file = session_path_for(site_root)
        self.window = tk.Toplevel(parent)
        self.window.title("JIHANKI Image Reconciler — Visual Review")
        self.window.geometry("1450x850")
        self.window.minsize(1120, 680)
        self.window.protocol("WM_DELETE_WINDOW", self._close)
        self._build_ui()
        self._populate_items()
        if self.items:
            self.site_tree.selection_set("0")
            self.site_tree.focus("0")
            self._on_site_selected()

    def _build_ui(self):
        outer = ttk.Frame(self.window, padding=12)
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 10))
        ttk.Label(header, text="Visual match review", font=("Segoe UI", 17, "bold")).pack(anchor="w")
        self.summary_var = tk.StringVar()
        ttk.Label(header, textvariable=self.summary_var, foreground="#555555").pack(anchor="w")
        self._refresh_summary()

        body = ttk.Panedwindow(outer, orient="horizontal")
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body, padding=(0, 0, 8, 0))
        center = ttk.Frame(body, padding=(8, 0, 8, 0))
        right = ttk.Frame(body, padding=(8, 0, 0, 0))
        body.add(left, weight=2)
        body.add(center, weight=2)
        body.add(right, weight=5)

        ttk.Label(left, text="Website assets", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        site_list_frame = ttk.Frame(left)
        site_list_frame.pack(fill="both", expand=True, pady=(6, 0))
        self.site_tree = ttk.Treeview(site_list_frame, columns=("status", "count"),
                                      show="tree headings", selectmode="browse")
        self.site_tree.heading("#0", text="Legacy filename")
        self.site_tree.heading("status", text="Status")
        self.site_tree.heading("count", text="Candidates")
        self.site_tree.column("#0", width=220, minwidth=140)
        self.site_tree.column("status", width=110, minwidth=90)
        self.site_tree.column("count", width=65, anchor="center")
        site_scroll = ttk.Scrollbar(site_list_frame, orient="vertical", command=self.site_tree.yview)
        self.site_tree.configure(yscrollcommand=site_scroll.set)
        self.site_tree.pack(side="left", fill="both", expand=True)
        site_scroll.pack(side="right", fill="y")
        self.site_tree.bind("<<TreeviewSelect>>", self._on_site_selected)

        ttk.Label(center, text="Backup candidates (best first)", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.candidate_tree = ttk.Treeview(center, columns=("phash", "dhash", "range"),
                                           show="tree headings", selectmode="browse")
        self.candidate_tree.heading("#0", text="iPhone backup file")
        self.candidate_tree.heading("phash", text="pHash")
        self.candidate_tree.heading("dhash", text="dHash")
        self.candidate_tree.heading("range", text="Range")
        self.candidate_tree.column("#0", width=230, minwidth=145)
        self.candidate_tree.column("phash", width=55, anchor="center")
        self.candidate_tree.column("dhash", width=55, anchor="center")
        self.candidate_tree.column("range", width=85, anchor="center")
        self.candidate_tree.pack(fill="both", expand=True, pady=(6, 0))
        self.candidate_tree.bind("<<TreeviewSelect>>", self._on_candidate_selected)

        previews = ttk.LabelFrame(right, text="Side-by-side comparison", padding=8)
        previews.pack(fill="both", expand=True)
        preview_row = ttk.Frame(previews)
        preview_row.pack(fill="both", expand=True)
        self.site_preview = PreviewPanel(preview_row, "Website version")
        self.site_preview.pack(side="left", fill="both", expand=True, padx=(0, 5))
        self.backup_preview = PreviewPanel(preview_row, "iPhone backup candidate")
        self.backup_preview.pack(side="left", fill="both", expand=True, padx=(5, 0))
        self.detail_var = tk.StringVar(value="Select a website image to inspect its candidate matches.")
        ttk.Label(right, textvariable=self.detail_var, wraplength=600).pack(fill="x", pady=(8, 0))

        controls = ttk.Frame(outer)
        controls.pack(fill="x", pady=(12, 0))
        ttk.Button(controls, text="Confirm selected candidate", command=self._confirm).pack(side="left")
        ttk.Button(controls, text="Mark website image unmatched", command=self._mark_unmatched).pack(side="left", padx=6)
        ttk.Button(controls, text="Reset decision", command=self._reset_decision).pack(side="left")
        ttk.Button(controls, text="Next pending", command=self._next_pending).pack(side="left", padx=(18, 6))
        self.copy_button = ttk.Button(
            controls, text="Replace website file with confirmed original",
            command=self._replace_confirmed, state="disabled"
        )
        self.copy_button.pack(side="left", padx=(12, 6))
        ttk.Button(controls, text="Save mapping log", command=self._save).pack(side="right")
        self.status_var = tk.StringVar(
            value=f"Session auto-saves to {self.session_file.name}. Confirm a match before replacing website content."
        )
        ttk.Label(outer, textvariable=self.status_var, foreground="#555555").pack(anchor="w", pady=(8, 0))
        self._autosave_session()

    def _populate_items(self):
        for index, item in enumerate(self.items):
            self.site_tree.insert("", "end", iid=str(index), text=self.site_labels[item.site.path],
                                  values=(self._item_status(item), len(item.candidates)))

    def _item_status(self, item):
        return "CONFIRMED" if item.decision == "confirmed" else (
            "UNMATCHED" if item.decision == "unmatched" else item.suggestion)

    def _refresh_item_row(self, index):
        item = self.items[index]
        self.site_tree.item(str(index), text=self.site_labels[item.site.path],
                            values=(self._item_status(item), len(item.candidates)))

    def _refresh_summary(self):
        confirmed = sum(item.decision == "confirmed" for item in self.items)
        unmatched = sum(item.decision == "unmatched" for item in self.items)
        pending = len(self.items) - confirmed - unmatched
        ambiguous = sum(item.suggestion == "AMBIGUOUS" and item.decision == "pending"
                        for item in self.items)
        self.summary_var.set(f"{len(self.items)} website images · {ambiguous} ambiguous · "
                             f"{confirmed} confirmed · {unmatched} unmatched · {pending} pending")

    def _on_site_selected(self, _event=None):
        selection = self.site_tree.selection()
        if not selection:
            return
        self.active_item_index = int(selection[0])
        item = self.items[self.active_item_index]
        for row in self.candidate_tree.get_children():
            self.candidate_tree.delete(row)
        for index, candidate in enumerate(item.candidates):
            self.candidate_tree.insert("", "end", iid=str(index), text=self.backup_labels[candidate.record.path],
                values=(candidate.phash_distance, candidate.dhash_distance,
                        "IN RANGE" if candidate.in_range else "OUTSIDE"))
        self.site_preview.show_image(item.site.path)
        self.backup_preview.show_image(None)
        if item.candidates:
            selected_index = item.decision_candidate_index if item.decision == "confirmed" else item.selected_index
            selected_index = max(0, min(selected_index or 0, len(item.candidates) - 1))
            item.selected_index = selected_index
            self.candidate_tree.selection_set(str(selected_index))
            self.candidate_tree.focus(str(selected_index))
            self._show_candidate(item, selected_index)
        else:
            self.detail_var.set("No backup candidates were indexed for this image.")
        self._refresh_summary()
        self._update_copy_button()

    def _on_candidate_selected(self, _event=None):
        if self.active_item_index is None:
            return
        selection = self.candidate_tree.selection()
        if not selection:
            return
        index = int(selection[0])
        item = self.items[self.active_item_index]
        item.selected_index = index
        self._show_candidate(item, index)
        self._update_copy_button()
        self._autosave_session()

    def _show_candidate(self, item, index):
        candidate = item.candidates[index]
        self.backup_preview.show_image(candidate.record.path)
        state = "within threshold" if candidate.in_range else "outside threshold"
        self.detail_var.set(f"Suggestion: {item.suggestion} · Candidate {index + 1}/{len(item.candidates)} · "
                            f"pHash: {candidate.phash_distance} · dHash: {candidate.dhash_distance} · {state}")

    def _update_copy_button(self):
        enabled = False
        if self.active_item_index is not None:
            item = self.items[self.active_item_index]
            enabled = (
                item.decision == "confirmed"
                and item.decision_candidate_index is not None
                and item.selected_index == item.decision_candidate_index
                and item.site.path.is_file()
                and item.candidates[item.decision_candidate_index].record.path.is_file()
                and item.site.path.suffix.lower() in TARGET_FORMATS
            )
        self.copy_button.configure(state="normal" if enabled else "disabled")

    def _autosave_session(self):
        try:
            save_review_session(
                self.site_root, self.backup_root, self.items,
                self.site_failures, self.backup_failures,
                self.site_total, self.backup_total, self.threshold
            )
            self.dirty = False
            return True
        except Exception as exc:
            self.dirty = True
            self.status_var.set(f"Session autosave failed: {exc}")
            return False

    def _replace_confirmed(self):
        if self.active_item_index is None:
            return
        item = self.items[self.active_item_index]
        candidate_index = item.decision_candidate_index
        if (item.decision != "confirmed" or candidate_index is None
                or item.selected_index != candidate_index):
            messagebox.showwarning(
                APP_TITLE, "Confirm the currently selected candidate before replacing website content.",
                parent=self.window
            )
            return
        source = item.candidates[candidate_index].record.path
        target = item.site.path
        backup_folder = self.site_root / REPLACEMENT_BACKUP_DIR
        answer = messagebox.askyesno(
            APP_TITLE,
            "Replace the image content of this website file with the selected iPhone original?\n\n"
            f"WEBSITE FILE (keeps this filename):\n{target}\n\n"
            f"IPHONE ORIGINAL:\n{source}\n\n"
            f"The current website file will first be backed up under:\n{backup_folder}\n\n"
            "This changes the website asset on disk. Continue?",
            parent=self.window
        )
        if not answer:
            return
        try:
            saved_original = replace_site_image(target, source, self.site_root, self.backup_root)
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"Could not replace website image:\n{exc}", parent=self.window)
            return
        item.replacement_backup = saved_original
        self.dirty = True
        self._autosave_session()
        self.status_var.set(
            f"Replaced {target.name}; previous content backed up to "
            f"{relative_name(saved_original, self.site_root)}"
        )
        messagebox.showinfo(
            APP_TITLE,
            f"Website image content replaced. The filename and extension were preserved.\n\n"
            f"Previous file backup:\n{saved_original}",
            parent=self.window
        )

    def _confirm(self):
        if self.active_item_index is None:
            return
        item = self.items[self.active_item_index]
        selection = self.candidate_tree.selection()
        if not selection or not item.candidates:
            messagebox.showwarning(APP_TITLE, "Select a backup candidate first.", parent=self.window)
            return
        item.selected_index = int(selection[0])
        item.decision_candidate_index = item.selected_index
        item.decision = "confirmed"
        self.dirty = True
        self._refresh_item_row(self.active_item_index)
        self._refresh_summary()
        self._update_copy_button()
        self._autosave_session()
        self.status_var.set(f"Confirmed: {item.site.path.name} → {item.candidates[item.selected_index].record.path.name}")

    def _mark_unmatched(self):
        if self.active_item_index is None:
            return
        item = self.items[self.active_item_index]
        item.decision = "unmatched"
        item.decision_candidate_index = None
        self.dirty = True
        self._refresh_item_row(self.active_item_index)
        self._refresh_summary()
        self._update_copy_button()
        self._autosave_session()
        self.status_var.set(f"Marked unmatched: {item.site.path.name}")

    def _reset_decision(self):
        if self.active_item_index is None:
            return
        item = self.items[self.active_item_index]
        item.decision = "pending"
        item.decision_candidate_index = None
        self.dirty = True
        self._refresh_item_row(self.active_item_index)
        self._refresh_summary()
        self._update_copy_button()
        self._autosave_session()
        self.status_var.set(f"Reset decision: {item.site.path.name}")

    def _next_pending(self):
        if not self.items:
            return
        start = self.active_item_index + 1 if self.active_item_index is not None else 0
        for index in list(range(start, len(self.items))) + list(range(0, start)):
            if self.items[index].decision == "pending":
                iid = str(index)
                self.site_tree.selection_set(iid)
                self.site_tree.focus(iid)
                self.site_tree.see(iid)
                self._on_site_selected()
                return
        messagebox.showinfo(APP_TITLE, "There are no pending items.", parent=self.window)

    def _save(self):
        try:
            report = write_report(self.site_root, self.backup_root, self.items,
                self.site_failures, self.backup_failures, self.site_total, self.backup_total,
                self.threshold)
        except OSError as exc:
            messagebox.showerror(APP_TITLE, f"Could not write report:\n{exc}", parent=self.window)
            return False
        if not self._autosave_session():
            messagebox.showwarning(
                APP_TITLE,
                "The mapping log was saved, but the review session could not be autosaved. "
                "Check the session file permissions.",
                parent=self.window
            )
        confirmed = sum(item.decision == "confirmed" for item in self.items)
        pending = sum(item.decision == "pending" for item in self.items)
        self.status_var.set(f"Saved {confirmed} confirmed mappings to {report}")
        messagebox.showinfo(APP_TITLE, f"Mapping log saved.\n\nConfirmed: {confirmed}\nPending: {pending}\n\n{report}",
                            parent=self.window)
        return True

    def _close(self):
        if not self._autosave_session():
            if not messagebox.askyesno(
                APP_TITLE,
                "The review session could not be saved. Close anyway and lose the latest review changes?",
                parent=self.window
            ):
                return
        answer = messagebox.askyesnocancel(
            APP_TITLE,
            "Save the plain-text mapping log before closing? Your review session is already autosaved.",
            parent=self.window
        )
        if answer is None:
            return
        if answer and not self._save():
            return
        self.window.destroy()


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
        ttk.Label(outer, text="Find original iPhone photos behind legacy website assets.",
                  foreground="#666666").pack(anchor="w", pady=(2, 18))
        self._folder_row(outer, "Website assets folder", self.site_dir)
        self._folder_row(outer, "iPhone backup folder", self.backup_dir)
        options = ttk.LabelFrame(outer, text="Matching", padding=12)
        options.pack(fill="x", pady=(14, 12))
        ttk.Label(options, text="Maximum pHash distance:").pack(side="left")
        ttk.Spinbox(options, from_=0, to=32, width=5, textvariable=self.threshold).pack(side="left", padx=(8, 12))
        ttk.Label(options, text="Lower is stricter. Start with 12; review candidates before refactoring.",
                  foreground="#666666").pack(side="left")
        safety = ttk.LabelFrame(outer, text="Safety", padding=12)
        safety.pack(fill="x")
        ttk.Label(safety, text="Read-only scan. Nothing is renamed, moved, deleted, or uploaded. "
                  "Only the mapping report is written to the website assets folder.",
                  wraplength=700).pack(anchor="w")
        actions = ttk.Frame(outer)
        actions.pack(fill="x", pady=(18, 10))
        self.run_button = ttk.Button(actions, text="Scan and review matches", command=self.start)
        self.run_button.pack(side="left")
        ttk.Button(actions, text="Open report folder", command=self.open_report_folder).pack(side="left", padx=8)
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
        site_text, backup_text = self.site_dir.get().strip(), self.backup_dir.get().strip()
        if not site_text or not backup_text:
            messagebox.showwarning(APP_TITLE, "Select both folders first.")
            return
        site, backup = Path(site_text).expanduser().resolve(), Path(backup_text).expanduser().resolve()
        if not site.is_dir() or not backup.is_dir():
            messagebox.showerror(APP_TITLE, "Both selected paths must be existing folders.")
            return
        if site == backup or site in backup.parents or backup in site.parents:
            messagebox.showerror(APP_TITLE, "Choose separate folders that do not contain one another.")
            return

        saved_session = session_path_for(site)
        if saved_session.is_file():
            choice = messagebox.askyesnocancel(
                APP_TITLE,
                "A saved review session exists for this website-assets folder.\n\n"
                "YES: Resume previous review (including confirmed decisions).\n"
                "NO: Start a fresh scan and replace the saved session when the new scan opens.\n"
                "CANCEL: Do nothing.",
            )
            if choice is None:
                return
            if choice:
                try:
                    session = load_review_session(site, backup)
                except Exception as exc:
                    restart = messagebox.askyesno(
                        APP_TITLE,
                        f"Could not resume the saved session:\n{exc}\n\nStart a fresh scan instead?"
                    )
                    if not restart:
                        return
                else:
                    self._review_window = ReviewWindow(
                        self.root, site, backup, session["items"],
                        session["site_failures"], session["backup_failures"],
                        session["site_total"], session["backup_total"], session["threshold"]
                    )
                    self.status.set("Resumed saved review session.")
                    return

        self.run_button.configure(state="disabled")
        self.progress.configure(value=0, maximum=100)
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.status.set("Starting scan…")
        threshold = max(0, min(32, self.threshold.get()))
        self.worker = threading.Thread(target=self._run_scan, args=(site, backup, threshold), daemon=True)
        self.worker.start()

    def _run_scan(self, site: Path, backup: Path, threshold: int):
        try:
            self.events.put(("status", "Indexing website assets…"))
            site_records, site_failures, site_total = index_folder(
                site, lambda current, total, name: self.events.put(("progress", "Website assets", current, total, name)))
            self.events.put(("status", "Indexing iPhone backup (including subfolders)…"))
            backup_records, backup_failures, backup_total = index_folder(
                backup, lambda current, total, name: self.events.put(("progress", "iPhone backup", current, total, name)))
            if not site_records:
                raise RuntimeError("No readable images were found in the website assets folder.")
            if not backup_records:
                raise RuntimeError("No readable images were found in the iPhone backup folder.")

            self.events.put(("status", "Ranking visual candidates…"))
            items = []
            for index, site_record in enumerate(site_records, 1):
                items.append(build_review_items([site_record], backup_records, threshold)[0])
                self.events.put(("match_progress", index, len(site_records), site_record.path.name))

            best_paths = []
            for item in items:
                valid = [candidate for candidate in item.candidates if candidate.in_range]
                if valid:
                    best_paths.append(valid[0].record.path)
            collisions = {path for path, count in Counter(best_paths).items() if count > 1}
            for item in items:
                valid = [candidate for candidate in item.candidates if candidate.in_range]
                if valid and valid[0].record.path in collisions:
                    item.suggestion = "AMBIGUOUS"
            priority = {"AMBIGUOUS": 0, "REVIEW": 1, "HIGH": 2, "NO MATCH": 3}
            items.sort(key=lambda item: (priority[item.suggestion], str(item.site.path).casefold()))

            self.events.put(("done", site, backup, items, site_failures, backup_failures,
                             site_total, backup_total, threshold))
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
                        self.progress.configure(value=(current / total) * 45)
                    self.status.set(f"{stage}: {current}/{total} — {name}")
                elif kind == "match_progress":
                    _, current, total, name = event
                    self.progress.configure(value=90 + (current / total) * 10)
                    self.status.set(f"Matching: {current}/{total} — {name}")
                elif kind == "done":
                    (_, site, backup, items, site_failures, backup_failures,
                     site_total, backup_total, threshold) = event
                    self.run_button.configure(state="normal")
                    self.progress.configure(value=100)
                    self.status.set("Indexing complete. Opening visual review…")
                    self._append_log(f"Indexed {site_total} website files and {backup_total} backup files.")
                    self._review_window = ReviewWindow(self.root, site, backup, items,
                        site_failures, backup_failures, site_total, backup_total, threshold)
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
