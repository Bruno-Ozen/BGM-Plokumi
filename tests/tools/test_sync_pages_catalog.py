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
    """Tests for syncing MP3 previews into docs/audio and docs/tracks.json."""

    def test_sync_copies_mp3s_preserves_hierarchy_and_builds_catalog(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            previews_dir = root / "previews"
            docs_dir = root / "docs"

            track_a = previews_dir / "kumiplok-main-theme" / "kumiplok-main-theme.mp3"
            track_b = previews_dir / "boss" / "final-phase.mp3"
            ignored_manifest = previews_dir / ".render-manifest.json"
            ignored_empty = previews_dir / "empty" / "broken.mp3"

            track_a.parent.mkdir(parents=True)
            track_b.parent.mkdir(parents=True)
            ignored_empty.parent.mkdir(parents=True)

            track_a.write_bytes(VALID_MP3)
            track_b.write_bytes(VALID_MP3 + b"\x01\x02")
            ignored_manifest.write_text("{}", encoding="utf-8")
            ignored_empty.write_bytes(b"")

            summary = sync_tool.sync_pages_catalog(previews_dir, docs_dir)

            self.assertEqual(summary.discovered, 2)
            self.assertEqual(summary.copied, 2)
            self.assertEqual(summary.unchanged, 0)
            self.assertEqual(summary.removed, 0)

            self.assertTrue(
                (docs_dir / "audio" / "kumiplok-main-theme" / "kumiplok-main-theme.mp3").is_file()
            )
            self.assertTrue((docs_dir / "audio" / "boss" / "final-phase.mp3").is_file())
            self.assertFalse((docs_dir / "audio" / ".render-manifest.json").exists())

            catalog = json.loads((docs_dir / "tracks.json").read_text(encoding="utf-8"))
            self.assertEqual(catalog["schema_version"], 1)
            self.assertEqual(len(catalog["tracks"]), 2)

            by_id = {t["id"]: t for t in catalog["tracks"]}
            self.assertEqual(
                by_id["kumiplok-main-theme/kumiplok-main-theme"]["title"],
                "Kumiplok - Main Theme (from Plokumi)",
            )
            self.assertEqual(
                by_id["kumiplok-main-theme/kumiplok-main-theme"]["file"],
                "audio/kumiplok-main-theme/kumiplok-main-theme.mp3",
            )
            self.assertEqual(by_id["boss/final-phase"]["title"], "Final Phase")
            self.assertEqual(by_id["boss/final-phase"]["file"], "audio/boss/final-phase.mp3")

            # Second sync without changes should report unchanged
            second = sync_tool.sync_pages_catalog(previews_dir, docs_dir)
            self.assertEqual(second.copied, 0)
            self.assertEqual(second.unchanged, 2)

    def test_sync_removes_stale_audio_and_updates_catalog(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            previews_dir = root / "previews"
            docs_dir = root / "docs"

            track_a = previews_dir / "track-a" / "track-a.mp3"
            track_a.parent.mkdir(parents=True)
            track_a.write_bytes(VALID_MP3)

            stale = docs_dir / "audio" / "removed" / "old.mp3"
            stale.parent.mkdir(parents=True)
            stale.write_bytes(VALID_MP3)

            summary = sync_tool.sync_pages_catalog(previews_dir, docs_dir)
            self.assertEqual(summary.removed, 1)
            self.assertFalse(stale.exists())
            self.assertFalse(stale.parent.exists())

            catalog = json.loads((docs_dir / "tracks.json").read_text(encoding="utf-8"))
            self.assertEqual([t["id"] for t in catalog["tracks"]], ["track-a/track-a"])

    def test_dry_run_does_not_modify_docs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            previews_dir = root / "previews"
            docs_dir = root / "docs"
            track = previews_dir / "theme" / "theme.mp3"
            track.parent.mkdir(parents=True)
            track.write_bytes(VALID_MP3)

            summary = sync_tool.sync_pages_catalog(previews_dir, docs_dir, dry_run=True)
            self.assertEqual(summary.copied, 1)
            self.assertFalse((docs_dir / "tracks.json").exists())
            self.assertFalse((docs_dir / "audio").exists())


if __name__ == "__main__":
    unittest.main()
