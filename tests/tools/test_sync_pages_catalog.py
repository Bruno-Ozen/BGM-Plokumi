#!/usr/bin/env python3
"""Unit tests for tools/audio/sync_pages_catalog.py."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools" / "audio"))

import sync_pages_catalog as sync_tool  # noqa: E402


VALID_MP3 = b"ID3\x03\x00\x00\x00\x00\x00\x00\xff\xfb\x90\x00"


class SyncPagesCatalogTests(unittest.TestCase):
    """Tests for syncing MuseScore and DAW previews into docs/."""

    def test_sync_merges_musescore_and_daw_sources(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ms_dir = root / "musescore-previews"
            daw_dir = root / "daw-previews"
            docs_dir = root / "docs"

            ms_track_a = ms_dir / "kumiplok-main-theme" / "kumiplok-main-theme.mp3"
            daw_track_a = daw_dir / "kumiplok-main-theme" / "kumiplok-main-theme.mp3"
            ms_track_b = ms_dir / "boss" / "final-phase.mp3"
            daw_track_c = daw_dir / "menu" / "menu-theme.mp3"

            for p in (ms_track_a, daw_track_a, ms_track_b, daw_track_c):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(VALID_MP3)

            summary = sync_tool.sync_pages_catalog(ms_dir, daw_dir, docs_dir)

            self.assertEqual(summary.tracks, 3)
            self.assertEqual(summary.copied, 4)
            self.assertEqual(summary.unchanged, 0)
            self.assertEqual(summary.removed, 0)

            catalog = json.loads((docs_dir / "tracks.json").read_text(encoding="utf-8"))
            self.assertEqual(catalog["schema_version"], 2)
            self.assertEqual(catalog["author"], "Bruno Henrique de Pinho")

            by_id = {t["id"]: t for t in catalog["tracks"]}

            # Track A has both MuseScore and DAW previews
            self.assertEqual(
                by_id["kumiplok-main-theme/kumiplok-main-theme"]["title"],
                "Kumiplok - Main Theme (from Plokumi)",
            )
            self.assertEqual(
                by_id["kumiplok-main-theme/kumiplok-main-theme"]["sources"]["musescore"]["file"],
                "audio/musescore/kumiplok-main-theme/kumiplok-main-theme.mp3",
            )
            self.assertEqual(
                by_id["kumiplok-main-theme/kumiplok-main-theme"]["sources"]["daw"]["file"],
                "audio/daw/kumiplok-main-theme/kumiplok-main-theme.mp3",
            )

            # Track B has only MuseScore
            self.assertIsNotNone(by_id["boss/final-phase"]["sources"]["musescore"])
            self.assertIsNone(by_id["boss/final-phase"]["sources"]["daw"])

            # Track C has only DAW
            self.assertIsNone(by_id["menu/menu-theme"]["sources"]["musescore"])
            self.assertIsNotNone(by_id["menu/menu-theme"]["sources"]["daw"])

            # Second sync without changes should report unchanged
            second = sync_tool.sync_pages_catalog(ms_dir, daw_dir, docs_dir)
            self.assertEqual(second.copied, 0)
            self.assertEqual(second.unchanged, 4)

    def test_sync_removes_stale_audio_and_updates_catalog(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ms_dir = root / "musescore-previews"
            daw_dir = root / "daw-previews"
            docs_dir = root / "docs"

            track_a = ms_dir / "track-a" / "track-a.mp3"
            track_a.parent.mkdir(parents=True)
            track_a.write_bytes(VALID_MP3)

            stale = docs_dir / "audio" / "daw" / "removed" / "old.mp3"
            stale.parent.mkdir(parents=True)
            stale.write_bytes(VALID_MP3)

            summary = sync_tool.sync_pages_catalog(ms_dir, daw_dir, docs_dir)
            self.assertEqual(summary.removed, 1)
            self.assertFalse(stale.exists())

            catalog = json.loads((docs_dir / "tracks.json").read_text(encoding="utf-8"))
            self.assertEqual([t["id"] for t in catalog["tracks"]], ["track-a/track-a"])

    def test_dry_run_does_not_modify_docs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ms_dir = root / "musescore-previews"
            daw_dir = root / "daw-previews"
            docs_dir = root / "docs"

            track = daw_dir / "theme" / "theme.mp3"
            track.parent.mkdir(parents=True)
            track.write_bytes(VALID_MP3)

            summary = sync_tool.sync_pages_catalog(ms_dir, daw_dir, docs_dir, dry_run=True)
            self.assertEqual(summary.copied, 1)
            self.assertFalse((docs_dir / "tracks.json").exists())
            self.assertFalse((docs_dir / "audio").exists())


if __name__ == "__main__":
    unittest.main()
