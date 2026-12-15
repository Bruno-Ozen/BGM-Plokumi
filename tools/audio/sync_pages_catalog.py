#!/usr/bin/env python3
"""Synchronize MuseScore and DAW MP3 previews into docs/ for GitHub Pages."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from typing import Any, Mapping, Sequence


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MUSESCORE_DIR = REPO_ROOT / "music" / "exports" / "musescore-previews"
DEFAULT_DAW_DIR = REPO_ROOT / "music" / "exports" / "daw-previews"
DEFAULT_DOCS_DIR = REPO_ROOT / "docs"

AUDIO_SUBDIR = "audio"
CATALOG_FILENAME = "tracks.json"
CATALOG_SCHEMA_VERSION = 2
DEFAULT_AUTHOR = "Bruno Henrique de Pinho"

DEFAULT_TITLE_OVERRIDES: dict[str, str] = {
    "kumiplok-main-theme": "Kumiplok - Main Theme (from Plokumi)",
}


@dataclass(frozen=True)
class SyncSummary:
    """Statistics produced by a catalog synchronization run."""

    tracks: int
    copied: int
    unchanged: int
    removed: int


def compute_sha256(file_path: Path) -> str:
    """Compute the SHA-256 hex digest of a file."""
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def files_are_identical(source: Path, destination: Path) -> bool:
    """Return True if destination exists and has identical size and SHA-256."""
    if not destination.is_file():
        return False
    if source.stat().st_size != destination.stat().st_size:
        return False
    return compute_sha256(source) == compute_sha256(destination)


def format_track_title(
    relative_mp3_path: Path,
    title_overrides: Mapping[str, str] | None = None,
) -> str:
    """Derive a human-readable track title from its relative MP3 path."""
    overrides = DEFAULT_TITLE_OVERRIDES if title_overrides is None else title_overrides
    stem = relative_mp3_path.stem
    rel_key = relative_mp3_path.with_suffix("").as_posix()

    if rel_key in overrides:
        return overrides[rel_key]
    if stem in overrides:
        return overrides[stem]

    words = [part for part in re.split(r"[-_]+", stem) if part]
    if not words:
        return stem
    return " ".join(word.capitalize() for word in words)


def discover_previews(previews_dir: Path) -> list[Path]:
    """Return sorted relative paths of all valid MP3 previews."""
    if not previews_dir.is_dir():
        return []

    resolved_root = previews_dir.resolve()
    found: list[Path] = []

    for path in resolved_root.rglob("*.mp3"):
        if not path.is_file():
            continue
        if any(part.startswith(".") for part in path.relative_to(resolved_root).parts):
            continue
        if path.stat().st_size == 0:
            continue
        found.append(path.relative_to(resolved_root))

    found.sort(key=lambda rel: rel.as_posix())
    return found


def write_json_atomic(target_path: Path, payload: Mapping[str, Any]) -> None:
    """Write JSON to disk atomically via a temporary file in the same directory."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target_path.name}.",
        suffix=".tmp",
        dir=target_path.parent,
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


def copy_file_atomic(source: Path, destination: Path) -> None:
    """Copy a file atomically via a temporary file in the destination directory."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{destination.name}.",
        suffix=".tmp",
        dir=destination.parent,
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        shutil.copyfile(source, tmp_path)
        os.replace(tmp_path, destination)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


def remove_stale_audio(
    audio_dir: Path,
    expected_files: set[Path],
    dry_run: bool = False,
) -> list[Path]:
    """Remove MP3 files in docs/audio that are no longer present in sources."""
    if not audio_dir.is_dir():
        return []

    resolved_expected = {path.resolve() for path in expected_files}
    removed: list[Path] = []

    for existing in sorted(audio_dir.rglob("*.mp3")):
        if existing.resolve() not in resolved_expected:
            removed.append(existing)
            if not dry_run:
                existing.unlink()

    if not dry_run and removed:
        for directory in sorted(
            (p for p in audio_dir.rglob("*") if p.is_dir()),
            key=lambda p: len(p.parts),
            reverse=True,
        ):
            try:
                directory.rmdir()
            except OSError:
                pass

    return removed


def sync_pages_catalog(
    musescore_dir: Path,
    daw_dir: Path,
    docs_dir: Path,
    dry_run: bool = False,
    verbose: bool = False,
    title_overrides: Mapping[str, str] | None = None,
    author: str = DEFAULT_AUTHOR,
) -> SyncSummary:
    """Synchronize MuseScore and DAW previews to docs/audio and update tracks.json."""
    audio_dir = docs_dir / AUDIO_SUBDIR
    catalog_path = docs_dir / CATALOG_FILENAME

    source_roots: dict[str, Path] = {
        "musescore": musescore_dir,
        "daw": daw_dir,
    }

    expected_destinations: set[Path] = set()
    grouped_tracks: dict[str, dict[str, Any]] = {}
    copied = 0
    unchanged = 0

    for source_kind, source_root in source_roots.items():
        for rel_path in discover_previews(source_root):
            src = source_root / rel_path
            dst = audio_dir / source_kind / rel_path
            expected_destinations.add(dst)

            if files_are_identical(src, dst):
                unchanged += 1
                if verbose:
                    print(f"Unchanged [{source_kind}]: {rel_path.as_posix()}")
            else:
                copied += 1
                if dry_run:
                    print(f"[DRY-RUN] Would copy [{source_kind}]: {rel_path.as_posix()}")
                else:
                    copy_file_atomic(src, dst)
                    if verbose:
                        print(f"Copied [{source_kind}]: {rel_path.as_posix()}")

            track_id = rel_path.with_suffix("").as_posix()
            if track_id not in grouped_tracks:
                category = rel_path.parts[0] if len(rel_path.parts) > 1 else "general"
                grouped_tracks[track_id] = {
                    "id": track_id,
                    "title": format_track_title(
                        rel_path, title_overrides=title_overrides
                    ),
                    "category": category,
                    "sources": {
                        "musescore": None,
                        "daw": None,
                    },
                }

            grouped_tracks[track_id]["sources"][source_kind] = {
                "file": (Path(AUDIO_SUBDIR) / source_kind / rel_path).as_posix(),
                "size_bytes": src.stat().st_size,
            }

    stale = remove_stale_audio(audio_dir, expected_destinations, dry_run=dry_run)
    for stale_path in stale:
        if dry_run:
            print(f"[DRY-RUN] Would remove: {stale_path}")
        elif verbose:
            print(f"Removed: {stale_path}")

    tracks = [grouped_tracks[key] for key in sorted(grouped_tracks)]
    catalog_payload = {
        "schema_version": CATALOG_SCHEMA_VERSION,
        "author": author,
        "tracks": tracks,
    }

    if not dry_run:
        audio_dir.mkdir(parents=True, exist_ok=True)
        write_json_atomic(catalog_path, catalog_payload)

    return SyncSummary(
        tracks=len(tracks),
        copied=copied,
        unchanged=unchanged,
        removed=len(stale),
    )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Sync MuseScore and DAW MP3 previews into docs/ for GitHub Pages."
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=DEFAULT_MUSESCORE_DIR,
        help=f"MuseScore previews directory (default: {DEFAULT_MUSESCORE_DIR}).",
    )
    parser.add_argument(
        "--daw-dir",
        type=Path,
        default=DEFAULT_DAW_DIR,
        help=f"DAW previews directory (default: {DEFAULT_DAW_DIR}).",
    )
    parser.add_argument(
        "--docs-dir",
        type=Path,
        default=DEFAULT_DOCS_DIR,
        help=f"Target GitHub Pages docs directory (default: {DEFAULT_DOCS_DIR}).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show planned changes without modifying docs/.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Print per-file sync details.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    try:
        summary = sync_pages_catalog(
            musescore_dir=args.source_dir,
            daw_dir=args.daw_dir,
            docs_dir=args.docs_dir,
            dry_run=args.dry_run,
            verbose=args.verbose,
        )
    except OSError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(
        f"Pages catalog sync complete: {summary.tracks} track(s), "
        f"{summary.copied} copied, {summary.unchanged} unchanged, "
        f"{summary.removed} removed."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
