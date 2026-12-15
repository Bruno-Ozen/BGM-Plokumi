#!/usr/bin/env python3
"""Unit tests for tools/audio/render_musescore_previews.py."""

from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools" / "audio"))

import render_musescore_previews as renderer  # noqa: E402


VALID_MP3_BYTES = b"ID3\x03\x00\x00\x00\x00\x00\x00\xff\xfb\x90\x00"


def _create_dummy_executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class ResolveAndVerifyTests(unittest.TestCase):
    """Tests for MuseScore 4 executable resolution and version checks."""

    def test_executable_resolution_priority(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cli_bin = _create_dummy_executable(tmp_path / "cli-ms4")
            env_bin = _create_dummy_executable(tmp_path / "env-ms4")

            resolved_cli = renderer.resolve_musescore_executable(
                cli_bin, env={"MUSESCORE_BIN": str(env_bin)}
            )
            self.assertEqual(resolved_cli, cli_bin.resolve())

            resolved_env = renderer.resolve_musescore_executable(
                None, env={"MUSESCORE_BIN": str(env_bin)}
            )
            self.assertEqual(resolved_env, env_bin.resolve())

    def test_missing_executable_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "nonexistent-musescore"
            with self.assertRaises(renderer.MuseScoreNotFoundError):
                renderer.resolve_musescore_executable(missing, env={})

    def test_rejects_musescore_2_version(self) -> None:
        fake_bin = Path("/tmp/fake-mscore")
        completed = subprocess.CompletedProcess(
            args=[str(fake_bin), "--version"],
            returncode=0,
            stdout="MuseScore 2.3.2\n",
            stderr="",
        )
        with mock.patch.object(renderer.subprocess, "run", return_value=completed):
            with self.assertRaises(renderer.MuseScoreVersionError):
                renderer.verify_musescore_version(fake_bin)

    def test_accepts_musescore_4_version(self) -> None:
        fake_bin = Path("/tmp/fake-ms4")
        completed = subprocess.CompletedProcess(
            args=[str(fake_bin), "--version"],
            returncode=0,
            stdout="MuseScore Studio 4.7.8\n",
            stderr="",
        )
        with mock.patch.object(renderer.subprocess, "run", return_value=completed):
            info = renderer.verify_musescore_version(fake_bin)
        self.assertEqual(info.version_number, "4.7.8")
        self.assertEqual(info.version_text, "MuseScore Studio 4.7.8")


class DiscoveryAndMappingTests(unittest.TestCase):
    """Tests for recursive score discovery, filtering, mapping, and collisions."""

    def test_discovers_mscx_and_mscz_and_ignores_unrelated_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_dir = root / "arrangements"
            output_dir = root / "previews"

            (source_dir / "kumiplok-main-theme").mkdir(parents=True)
            (source_dir / "boss" / "phase-2").mkdir(parents=True)

            score_a = source_dir / "kumiplok-main-theme" / "kumiplok-main-theme.mscx"
            score_b = source_dir / "boss" / "phase-2" / "boss-theme.MSCZ"
            ignored_json = source_dir / "kumiplok-main-theme" / "audiosettings.json"
            ignored_txt = source_dir / "README.md"

            score_a.write_text("<museScore/>", encoding="utf-8")
            score_b.write_bytes(b"PK\x03\x04")
            ignored_json.write_text("{}", encoding="utf-8")
            ignored_txt.write_text("# readme", encoding="utf-8")

            targets = renderer.discover_scores(source_dir, output_dir)

            self.assertEqual(
                [t.manifest_key for t in targets],
                [
                    "boss/phase-2/boss-theme.MSCZ",
                    "kumiplok-main-theme/kumiplok-main-theme.mscx",
                ],
            )
            self.assertEqual(
                targets[0].output_path,
                output_dir / "boss" / "phase-2" / "boss-theme.mp3",
            )
            self.assertEqual(
                targets[1].output_path,
                output_dir / "kumiplok-main-theme" / "kumiplok-main-theme.mp3",
            )

    def test_detects_output_filename_collisions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_dir = root / "arrangements"
            output_dir = root / "previews"
            (source_dir / "theme").mkdir(parents=True)

            (source_dir / "theme" / "main.mscx").write_text("<a/>", encoding="utf-8")
            (source_dir / "theme" / "main.mscz").write_bytes(b"PK")

            with self.assertRaises(renderer.ScoreCollisionError):
                renderer.discover_scores(source_dir, output_dir)


class PipelineBehaviorTests(unittest.TestCase):
    """End-to-end pipeline tests with mocked MuseScore subprocess calls."""

    def _setup_workspace(self, tmp_path: Path) -> tuple[Path, Path, Path, Path]:
        source_dir = tmp_path / "sources"
        output_dir = tmp_path / "previews"
        (source_dir / "kumiplok-main-theme").mkdir(parents=True)
        score = source_dir / "kumiplok-main-theme" / "kumiplok-main-theme.mscx"
        score.write_text("<museScore>v1</museScore>", encoding="utf-8")
        ms_bin = _create_dummy_executable(tmp_path / "MuseScore4.AppImage")
        return source_dir, output_dir, score, ms_bin

    def _make_subprocess_mock(self, payload: bytes = VALID_MP3_BYTES):
        def _fake_run(cmd, **kwargs):
            if cmd[1] == "--version":
                return subprocess.CompletedProcess(
                    args=cmd,
                    returncode=0,
                    stdout="MuseScore Studio 4.7.8\n",
                    stderr="",
                )
            out_index = cmd.index("-o") + 1
            out_file = Path(cmd[out_index])
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_bytes(payload)
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="", stderr=""
            )

        return _fake_run

    def test_incremental_render_skip_and_re_render_on_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source_dir, output_dir, score, ms_bin = self._setup_workspace(tmp_path)
            config = renderer.RenderConfig(
                source_dir=source_dir,
                output_dir=output_dir,
                musescore_bin=ms_bin,
            )

            fake_run = mock.Mock(side_effect=self._make_subprocess_mock())
            with mock.patch.object(renderer.subprocess, "run", fake_run):
                with contextlib.redirect_stdout(io.StringIO()):
                    first = renderer.run_pipeline(config)

            self.assertEqual(first.rendered, 1)
            self.assertEqual(first.skipped, 0)
            self.assertEqual(first.failed, 0)

            expected_mp3 = (
                output_dir / "kumiplok-main-theme" / "kumiplok-main-theme.mp3"
            )
            manifest_path = output_dir / renderer.MANIFEST_FILENAME
            self.assertTrue(expected_mp3.is_file())
            self.assertTrue(manifest_path.is_file())

            # Second run without changes should skip rendering.
            fake_run.reset_mock()
            with mock.patch.object(renderer.subprocess, "run", fake_run):
                with contextlib.redirect_stdout(io.StringIO()):
                    second = renderer.run_pipeline(config)

            self.assertEqual(second.rendered, 0)
            self.assertEqual(second.skipped, 1)
            # Only --version should have been invoked.
            self.assertEqual(fake_run.call_count, 1)

            # Modify score content -> should re-render.
            score.write_text("<museScore>v2</museScore>", encoding="utf-8")
            fake_run.reset_mock()
            with mock.patch.object(renderer.subprocess, "run", fake_run):
                with contextlib.redirect_stdout(io.StringIO()):
                    third = renderer.run_pipeline(config)

            self.assertEqual(third.rendered, 1)
            self.assertEqual(third.skipped, 0)

    def test_force_renders_even_when_up_to_date(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source_dir, output_dir, _, ms_bin = self._setup_workspace(tmp_path)
            base_config = renderer.RenderConfig(
                source_dir=source_dir,
                output_dir=output_dir,
                musescore_bin=ms_bin,
            )

            with mock.patch.object(
                renderer.subprocess,
                "run",
                side_effect=self._make_subprocess_mock(),
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    renderer.run_pipeline(base_config)

            force_config = renderer.RenderConfig(
                source_dir=source_dir,
                output_dir=output_dir,
                musescore_bin=ms_bin,
                force=True,
            )
            with mock.patch.object(
                renderer.subprocess,
                "run",
                side_effect=self._make_subprocess_mock(),
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    summary = renderer.run_pipeline(force_config)

            self.assertEqual(summary.rendered, 1)
            self.assertEqual(summary.skipped, 0)

    def test_re_renders_when_mp3_is_missing_or_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source_dir, output_dir, _, ms_bin = self._setup_workspace(tmp_path)
            config = renderer.RenderConfig(
                source_dir=source_dir,
                output_dir=output_dir,
                musescore_bin=ms_bin,
            )

            with mock.patch.object(
                renderer.subprocess,
                "run",
                side_effect=self._make_subprocess_mock(),
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    renderer.run_pipeline(config)

            mp3_path = output_dir / "kumiplok-main-theme" / "kumiplok-main-theme.mp3"
            # Corrupt to 0 bytes -> must re-render.
            mp3_path.write_bytes(b"")
            with mock.patch.object(
                renderer.subprocess,
                "run",
                side_effect=self._make_subprocess_mock(),
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    summary_empty = renderer.run_pipeline(config)
            self.assertEqual(summary_empty.rendered, 1)
            self.assertEqual(mp3_path.read_bytes(), VALID_MP3_BYTES)

            # Delete MP3 -> must re-render.
            mp3_path.unlink()
            with mock.patch.object(
                renderer.subprocess,
                "run",
                side_effect=self._make_subprocess_mock(),
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    summary_missing = renderer.run_pipeline(config)
            self.assertEqual(summary_missing.rendered, 1)
            self.assertTrue(mp3_path.is_file())

    def test_handles_empty_output_and_subprocess_failure_and_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source_dir, output_dir, _, ms_bin = self._setup_workspace(tmp_path)
            config = renderer.RenderConfig(
                source_dir=source_dir,
                output_dir=output_dir,
                musescore_bin=ms_bin,
                timeout_seconds=10,
            )

            # 1. MuseScore produces empty file
            with mock.patch.object(
                renderer.subprocess,
                "run",
                side_effect=self._make_subprocess_mock(payload=b""),
            ):
                with (
                    contextlib.redirect_stdout(io.StringIO()),
                    contextlib.redirect_stderr(io.StringIO()),
                ):
                    summary = renderer.run_pipeline(config)

            self.assertEqual(summary.failed, 1)
            self.assertEqual(summary.rendered, 0)
            self.assertFalse(
                (output_dir / "kumiplok-main-theme" / "kumiplok-main-theme.mp3").exists()
            )
            self.assertEqual(list(output_dir.rglob("*.tmp*.mp3")), [])

            # 2. Subprocess non-zero exit
            def _fail_run(cmd, **kwargs):
                if cmd[1] == "--version":
                    return subprocess.CompletedProcess(
                        cmd, 0, "MuseScore Studio 4.7.8\n", ""
                    )
                return subprocess.CompletedProcess(cmd, 1, "", "Export failed")

            with mock.patch.object(renderer.subprocess, "run", side_effect=_fail_run):
                with (
                    contextlib.redirect_stdout(io.StringIO()),
                    contextlib.redirect_stderr(io.StringIO()),
                ):
                    summary_fail = renderer.run_pipeline(config)
            self.assertEqual(summary_fail.failed, 1)

            # 3. Subprocess timeout
            def _timeout_run(cmd, **kwargs):
                if cmd[1] == "--version":
                    return subprocess.CompletedProcess(
                        cmd, 0, "MuseScore Studio 4.7.8\n", ""
                    )
                raise subprocess.TimeoutExpired(cmd=cmd, timeout=10)

            with mock.patch.object(
                renderer.subprocess, "run", side_effect=_timeout_run
            ):
                with (
                    contextlib.redirect_stdout(io.StringIO()),
                    contextlib.redirect_stderr(io.StringIO()),
                ):
                    summary_timeout = renderer.run_pipeline(config)
            self.assertEqual(summary_timeout.failed, 1)

    def test_dry_run_makes_no_filesystem_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source_dir, output_dir, _, ms_bin = self._setup_workspace(tmp_path)
            stale = output_dir / "obsolete" / "old.mp3"
            stale.parent.mkdir(parents=True)
            stale.write_bytes(VALID_MP3_BYTES)

            config = renderer.RenderConfig(
                source_dir=source_dir,
                output_dir=output_dir,
                musescore_bin=ms_bin,
                dry_run=True,
            )

            fake_run = mock.Mock(side_effect=self._make_subprocess_mock())
            with mock.patch.object(renderer.subprocess, "run", fake_run):
                with contextlib.redirect_stdout(io.StringIO()):
                    summary = renderer.run_pipeline(config)

            self.assertEqual(summary.rendered, 1)
            self.assertEqual(summary.removed_stale, 1)
            self.assertEqual(fake_run.call_count, 1)  # Only --version
            self.assertTrue(stale.exists())
            self.assertFalse(
                (output_dir / "kumiplok-main-theme" / "kumiplok-main-theme.mp3").exists()
            )
            self.assertFalse((output_dir / renderer.MANIFEST_FILENAME).exists())

    def test_stale_preview_and_manifest_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source_dir, output_dir, _, ms_bin = self._setup_workspace(tmp_path)
            stale = output_dir / "removed-track" / "removed-track.mp3"
            stale.parent.mkdir(parents=True)
            stale.write_bytes(VALID_MP3_BYTES)

            manifest_path = output_dir / renderer.MANIFEST_FILENAME
            renderer.save_manifest_atomic(
                manifest_path,
                {
                    "removed-track/removed-track.mscx": {
                        "source_sha256": "abc",
                        "musescore_version": "4.7.8",
                        "sound_profile": "MuseScore Basic",
                        "output_relpath": "removed-track/removed-track.mp3",
                        "output_size": len(VALID_MP3_BYTES),
                    }
                },
            )

            config = renderer.RenderConfig(
                source_dir=source_dir,
                output_dir=output_dir,
                musescore_bin=ms_bin,
            )

            with mock.patch.object(
                renderer.subprocess,
                "run",
                side_effect=self._make_subprocess_mock(),
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    summary = renderer.run_pipeline(config)

            self.assertEqual(summary.removed_stale, 1)
            self.assertFalse(stale.exists())
            saved = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertNotIn("removed-track/removed-track.mscx", saved["entries"])
            self.assertIn(
                "kumiplok-main-theme/kumiplok-main-theme.mscx", saved["entries"]
            )


if __name__ == "__main__":
    unittest.main()
