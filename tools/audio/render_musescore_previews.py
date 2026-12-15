#!/usr/bin/env python3
"""Render MP3 previews for MuseScore 4 arrangements in BGM-Plokumi."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Any, Literal, Mapping, Sequence


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE_DIR = REPO_ROOT / "music" / "sources" / "arrangements"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "music" / "exports" / "musescore-previews"
DEFAULT_MUSESCORE_BIN = (
    Path.home() / "Documentos" / "MuseScore-Studio-4.7.8.AppImage"
)

DEFAULT_SOUND_PROFILE = "MuseScore Basic"
DEFAULT_TIMEOUT_SECONDS = 600
VERSION_TIMEOUT_SECONDS = 60

MANIFEST_FILENAME = ".render-manifest.json"
MANIFEST_SCHEMA_VERSION = 1
SCORE_EXTENSIONS = frozenset({".mscx", ".mscz"})

OutcomeStatus = Literal["rendered", "skipped", "failed", "dry_run"]


class PreviewRendererError(Exception):
    """Base exception for preview rendering configuration and execution errors."""


class MuseScoreNotFoundError(PreviewRendererError):
    """Raised when no valid MuseScore 4 executable can be located."""


class MuseScoreVersionError(PreviewRendererError):
    """Raised when the executable is not a supported MuseScore 4 release."""


class ScoreCollisionError(PreviewRendererError):
    """Raised when two or more scores map to the same output MP3 path."""


class RenderExecutionError(PreviewRendererError):
    """Raised when MuseScore fails to render a valid MP3 preview."""


@dataclass(frozen=True)
class MuseScoreInfo:
    """Resolved MuseScore 4 executable and its detected version."""

    executable: Path
    version_text: str
    version_number: str


@dataclass(frozen=True)
class ScoreTarget:
    """Mapping between a source score file and its target MP3 preview."""

    source_path: Path
    relative_path: Path
    output_path: Path

    @property
    def manifest_key(self) -> str:
        """Return a stable POSIX-style key for manifest lookups."""
        return self.relative_path.as_posix()


@dataclass(frozen=True)
class RenderConfig:
    """Runtime configuration for the preview renderer."""

    source_dir: Path
    output_dir: Path
    musescore_bin: Path | None
    sound_profile: str = DEFAULT_SOUND_PROFILE
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    force: bool = False
    dry_run: bool = False
    verbose: bool = False


@dataclass(frozen=True)
class ScoreOutcome:
    """Result of processing a single score."""

    target: ScoreTarget
    status: OutcomeStatus
    reason: str
    error_detail: str | None = None


@dataclass
class RenderSummary:
    """Aggregated statistics for a rendering run."""

    discovered: int
    rendered: int = 0
    skipped: int = 0
    failed: int = 0
    removed_stale: int = 0
    outcomes: list[ScoreOutcome] = field(default_factory=list)


def resolve_musescore_executable(
    cli_bin: Path | None,
    env: Mapping[str, str] | None = None,
) -> Path:
    """Resolve the MuseScore 4 executable according to strict priority.

    Priority:
    1. Explicit ``--musescore-bin`` CLI argument.
    2. ``MUSESCORE_BIN`` environment variable.
    3. Default local AppImage path (``~/Documentos/MuseScore-Studio-4.7.8.AppImage``).

    System-wide MuseScore 2 installations (e.g. ``/usr/bin/mscore``) are never
    selected automatically.
    """
    environment = os.environ if env is None else env
    env_bin = environment.get("MUSESCORE_BIN", "").strip()

    if cli_bin is not None:
        candidate = cli_bin.expanduser()
        source_label = "--musescore-bin"
    elif env_bin:
        candidate = Path(env_bin).expanduser()
        source_label = "MUSESCORE_BIN"
    else:
        candidate = DEFAULT_MUSESCORE_BIN
        source_label = "default local AppImage path"

    if not candidate.is_file():
        raise MuseScoreNotFoundError(
            f"MuseScore 4 executable not found via {source_label}: {candidate}"
        )

    resolved = candidate.resolve()
    if not os.access(resolved, os.X_OK):
        raise MuseScoreNotFoundError(
            f"MuseScore 4 executable is not executable: {resolved} "
            "(try running chmod +x)"
        )

    return resolved


def verify_musescore_version(
    executable: Path,
    timeout_seconds: int = VERSION_TIMEOUT_SECONDS,
) -> MuseScoreInfo:
    """Verify that the given executable is MuseScore Studio 4.x."""
    try:
        result = subprocess.run(
            [str(executable), "--version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise MuseScoreVersionError(
            f"Timed out after {timeout_seconds}s while checking MuseScore version: "
            f"{executable}"
        ) from exc
    except OSError as exc:
        raise MuseScoreVersionError(
            f"Failed to execute MuseScore ({executable}): {exc}"
        ) from exc

    combined_output = "\n".join(
        part.strip() for part in (result.stdout, result.stderr) if part.strip()
    )

    if result.returncode != 0:
        raise MuseScoreVersionError(
            f"MuseScore --version exited with code {result.returncode}: "
            f"{combined_output or 'no output'}"
        )

    match = re.search(r"\b(4\.\d+\.\d+)\b", combined_output)
    if not match:
        raise MuseScoreVersionError(
            "MuseScore Studio 4 is required; refusing unsupported version. "
            f"Detected output: {combined_output or 'empty'}"
        )

    version_number = match.group(1)
    first_line = combined_output.splitlines()[0].strip()
    return MuseScoreInfo(
        executable=executable,
        version_text=first_line,
        version_number=version_number,
    )


def discover_scores(source_dir: Path, output_dir: Path) -> list[ScoreTarget]:
    """Recursively discover MuseScore files and validate output mappings."""
    if not source_dir.is_dir():
        raise PreviewRendererError(
            f"Source arrangements directory not found: {source_dir}"
        )

    resolved_source = source_dir.resolve()
    resolved_output = output_dir.resolve()

    candidates: list[Path] = []
    for path in resolved_source.rglob("*"):
        if not path.is_file():
            continue
        if path.is_relative_to(resolved_output):
            continue
        if path.suffix.lower() in SCORE_EXTENSIONS:
            candidates.append(path)

    targets: list[ScoreTarget] = []
    output_owners: dict[Path, list[Path]] = {}

    for source_path in candidates:
        relative_path = source_path.relative_to(resolved_source)
        output_path = (output_dir / relative_path).with_suffix(".mp3")
        targets.append(
            ScoreTarget(
                source_path=source_path,
                relative_path=relative_path,
                output_path=output_path,
            )
        )
        output_owners.setdefault(output_path.resolve(), []).append(relative_path)

    collisions = {
        out_path: sources
        for out_path, sources in output_owners.items()
        if len(sources) > 1
    }
    if collisions:
        details = "; ".join(
            f"{out_path.name} <- [{', '.join(s.as_posix() for s in sorted(srcs))}]"
            for out_path, srcs in sorted(collisions.items())
        )
        raise ScoreCollisionError(
            f"Multiple source scores map to the same MP3 output: {details}"
        )

    targets.sort(key=lambda target: target.manifest_key)
    return targets


def compute_file_sha256(file_path: Path) -> str:
    """Compute the SHA-256 hex digest of a file."""
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def is_valid_mp3(file_path: Path) -> tuple[bool, str]:
    """Check whether a file exists, is non-empty, and starts with an MP3 header."""
    if not file_path.is_file():
        return False, "Preview MP3 is missing"

    size = file_path.stat().st_size
    if size == 0:
        return False, "Preview MP3 is empty (0 bytes)"

    with file_path.open("rb") as handle:
        header = handle.read(3)

    if header.startswith(b"ID3"):
        return True, "Valid MP3 (ID3)"

    if len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xE0) == 0xE0:
        return True, "Valid MP3 (MPEG frame sync)"

    return False, "Preview MP3 has an invalid header"


def load_manifest(manifest_path: Path) -> dict[str, dict[str, Any]]:
    """Load the incremental render manifest, returning an empty map if absent/invalid."""
    if not manifest_path.is_file():
        return {}

    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}

    if not isinstance(raw, dict):
        return {}
    if raw.get("schema_version") != MANIFEST_SCHEMA_VERSION:
        return {}

    entries = raw.get("entries")
    if not isinstance(entries, dict):
        return {}

    return {
        str(key): dict(value)
        for key, value in entries.items()
        if isinstance(key, str) and isinstance(value, dict)
    }


def save_manifest_atomic(
    manifest_path: Path,
    entries: Mapping[str, Mapping[str, Any]],
) -> None:
    """Atomically write the render manifest JSON to disk."""
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "entries": {key: dict(entries[key]) for key in sorted(entries)},
    }
    serialized = json.dumps(payload, indent=2, sort_keys=True) + "\n"

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{manifest_path.name}.",
        suffix=".tmp",
        dir=manifest_path.parent,
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, manifest_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


def evaluate_render_need(
    target: ScoreTarget,
    source_sha256: str,
    musescore_version: str,
    sound_profile: str,
    manifest_entries: Mapping[str, Mapping[str, Any]],
    force: bool,
) -> tuple[bool, str]:
    """Determine whether a score needs rendering and return the reason."""
    if force:
        return True, "Forced re-render requested"

    valid, mp3_reason = is_valid_mp3(target.output_path)
    if not valid:
        return True, mp3_reason

    entry = manifest_entries.get(target.manifest_key)
    if entry is None:
        return True, "No manifest record for preview"

    if entry.get("source_sha256") != source_sha256:
        return True, "Source score changed"

    if entry.get("musescore_version") != musescore_version:
        return True, (
            f"MuseScore version changed ({entry.get('musescore_version')} -> "
            f"{musescore_version})"
        )

    if entry.get("sound_profile") != sound_profile:
        return True, "Sound profile changed"

    expected_rel = target.relative_path.with_suffix(".mp3").as_posix()
    if entry.get("output_relpath") != expected_rel:
        return True, "Output mapping changed"

    return False, "Preview is up to date"


def build_render_command(
    executable: Path,
    source_file: Path,
    output_file: Path,
    sound_profile: str,
) -> list[str]:
    """Build the MuseScore 4 CLI command for MP3 export."""
    return [
        str(executable),
        "--sound-profile",
        sound_profile,
        "-o",
        str(output_file),
        str(source_file),
    ]


def render_score(
    executable: Path,
    target: ScoreTarget,
    sound_profile: str,
    timeout_seconds: int,
    verbose: bool = False,
) -> tuple[int, str]:
    """Render a single score to MP3 atomically via a temporary file.

    Returns a tuple of ``(output_size_bytes, captured_output)``.
    """
    target.output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_file = target.output_path.with_name(
        f".{target.output_path.stem}.tmp.{os.getpid()}.mp3"
    )

    command = build_render_command(
        executable=executable,
        source_file=target.source_path,
        output_file=temporary_file,
        sound_profile=sound_profile,
    )

    if verbose:
        print(f"      Command: {' '.join(command)}")

    try:
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise RenderExecutionError(
                f"MuseScore timed out after {timeout_seconds}s while rendering "
                f"{target.manifest_key}"
            ) from exc
        except OSError as exc:
            raise RenderExecutionError(
                f"Failed to invoke MuseScore for {target.manifest_key}: {exc}"
            ) from exc

        captured = "\n".join(
            part.strip()
            for part in (result.stdout, result.stderr)
            if part and part.strip()
        )

        if result.returncode != 0:
            detail = f" (output: {captured})" if captured else ""
            raise RenderExecutionError(
                f"MuseScore exited with code {result.returncode}{detail}"
            )

        valid, mp3_reason = is_valid_mp3(temporary_file)
        if not valid:
            raise RenderExecutionError(
                f"MuseScore finished but produced an invalid output: {mp3_reason}"
            )

        output_size = temporary_file.stat().st_size
        os.replace(temporary_file, target.output_path)
        return output_size, captured
    finally:
        if temporary_file.exists():
            temporary_file.unlink()


def remove_stale_previews(
    output_dir: Path,
    expected_outputs: set[Path],
    dry_run: bool = False,
) -> list[Path]:
    """Remove MP3 previews that no longer correspond to any source score."""
    if not output_dir.is_dir():
        return []

    resolved_expected = {path.resolve() for path in expected_outputs}
    removed: list[Path] = []

    for audio_file in sorted(output_dir.rglob("*.mp3")):
        if audio_file.resolve() not in resolved_expected:
            removed.append(audio_file)
            if not dry_run:
                audio_file.unlink()

    if not dry_run and removed:
        for directory in sorted(
            (p for p in output_dir.rglob("*") if p.is_dir()),
            key=lambda p: len(p.parts),
            reverse=True,
        ):
            try:
                directory.rmdir()
            except OSError:
                pass

    return removed


def build_manifest_entry(
    target: ScoreTarget,
    source_sha256: str,
    musescore_version: str,
    sound_profile: str,
    output_size: int,
) -> dict[str, Any]:
    """Create a manifest record for a successfully rendered preview."""
    return {
        "source_sha256": source_sha256,
        "musescore_version": musescore_version,
        "sound_profile": sound_profile,
        "output_relpath": target.relative_path.with_suffix(".mp3").as_posix(),
        "output_size": output_size,
    }


def _display_path(path: Path) -> str:
    """Format a path relative to REPO_ROOT when possible."""
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def run_pipeline(config: RenderConfig) -> RenderSummary:
    """Execute the full preview discovery, incremental check, and render flow."""
    print("BGM-Plokumi | MuseScore Preview Renderer")
    print("=" * 41)
    print()

    executable = resolve_musescore_executable(config.musescore_bin)
    musescore = verify_musescore_version(executable)

    print(f"MuseScore: {musescore.version_text}")
    if config.verbose:
        print(f"Binary:    {musescore.executable}")
    print(f"Profile:   {config.sound_profile}")
    print(f"Source:    {_display_path(config.source_dir)}")
    print(f"Output:    {_display_path(config.output_dir)}")
    if config.dry_run:
        print("Mode:      DRY RUN (no files will be modified)")
    elif config.force:
        print("Mode:      FORCE (re-rendering all scores)")
    print()

    targets = discover_scores(config.source_dir, config.output_dir)
    if not targets:
        raise PreviewRendererError(
            f"No MuseScore (.mscx or .mscz) files found in {config.source_dir}"
        )

    print(f"Discovered {len(targets)} score(s).")
    print()

    manifest_path = config.output_dir / MANIFEST_FILENAME
    manifest_entries = load_manifest(manifest_path)
    summary = RenderSummary(discovered=len(targets))
    total = len(targets)

    for index, target in enumerate(targets, start=1):
        print(f"[{index}/{total}] {target.manifest_key}")
        source_sha256 = compute_file_sha256(target.source_path)
        needs_render, reason = evaluate_render_need(
            target=target,
            source_sha256=source_sha256,
            musescore_version=musescore.version_number,
            sound_profile=config.sound_profile,
            manifest_entries=manifest_entries,
            force=config.force,
        )

        if not needs_render:
            print(f"      {reason}. Skipping.")
            summary.skipped += 1
            summary.outcomes.append(
                ScoreOutcome(target=target, status="skipped", reason=reason)
            )
            continue

        if config.dry_run:
            print(f"      Would render MP3 ({reason}).")
            summary.rendered += 1
            summary.outcomes.append(
                ScoreOutcome(target=target, status="dry_run", reason=reason)
            )
            continue

        if config.verbose:
            print(f"      Reason: {reason}")
        print("      Rendering MP3...")

        try:
            output_size, captured = render_score(
                executable=musescore.executable,
                target=target,
                sound_profile=config.sound_profile,
                timeout_seconds=config.timeout_seconds,
                verbose=config.verbose,
            )
        except RenderExecutionError as exc:
            print(f"      FAILED: {exc}", file=sys.stderr)
            summary.failed += 1
            summary.outcomes.append(
                ScoreOutcome(
                    target=target,
                    status="failed",
                    reason=reason,
                    error_detail=str(exc),
                )
            )
            continue

        if config.verbose and captured:
            for line in captured.splitlines():
                print(f"      [musescore] {line}")

        manifest_entries[target.manifest_key] = build_manifest_entry(
            target=target,
            source_sha256=source_sha256,
            musescore_version=musescore.version_number,
            sound_profile=config.sound_profile,
            output_size=output_size,
        )
        save_manifest_atomic(manifest_path, manifest_entries)

        print(f"      Success ({output_size} bytes)")
        summary.rendered += 1
        summary.outcomes.append(
            ScoreOutcome(target=target, status="rendered", reason=reason)
        )

    expected_outputs = {target.output_path for target in targets}
    stale_files = remove_stale_previews(
        config.output_dir,
        expected_outputs,
        dry_run=config.dry_run,
    )
    summary.removed_stale = len(stale_files)
    for stale_file in stale_files:
        prefix = "Would remove stale preview" if config.dry_run else "Removed stale preview"
        print(f"\n{prefix}: {_display_path(stale_file)}")

    if not config.dry_run:
        active_keys = {target.manifest_key for target in targets}
        pruned_entries = {
            key: value for key, value in manifest_entries.items() if key in active_keys
        }
        if pruned_entries or manifest_path.exists():
            save_manifest_atomic(manifest_path, pruned_entries)

    print()
    print("=" * 41)
    print("Rendering summary")
    print()
    print(f"Scores discovered: {summary.discovered}")
    rendered_label = "Would render:" if config.dry_run else "Rendered:    "
    print(f"{rendered_label}      {summary.rendered}")
    print(f"Skipped:           {summary.skipped}")
    print(f"Failed:            {summary.failed}")
    if summary.removed_stale:
        stale_label = "Would remove:" if config.dry_run else "Removed stale:"
        print(f"{stale_label:<18} {summary.removed_stale}")
    print()

    if summary.failed > 0:
        print("Completed with rendering failures.", file=sys.stderr)
    elif config.dry_run:
        print("Dry run complete.")
    else:
        print("All previews are up to date.")

    return summary


def parse_args(argv: Sequence[str] | None = None) -> RenderConfig:
    """Parse CLI arguments into a RenderConfig instance."""
    parser = argparse.ArgumentParser(
        description=(
            "Render MP3 previews for MuseScore 4 arrangements in BGM-Plokumi."
        ),
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-render all discovered scores even if previews are up to date.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show which scores would be rendered without modifying files.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Print detailed diagnostic information during execution.",
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=DEFAULT_SOURCE_DIR,
        help=f"Directory containing arrangement scores (default: {DEFAULT_SOURCE_DIR}).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Directory for generated MP3 previews (default: {DEFAULT_OUTPUT_DIR}).",
    )
    parser.add_argument(
        "--musescore-bin",
        type=Path,
        default=None,
        help=(
            "Explicit path to the MuseScore 4 executable "
            "(overrides MUSESCORE_BIN and the default AppImage path)."
        ),
    )
    parser.add_argument(
        "--sound-profile",
        default=DEFAULT_SOUND_PROFILE,
        help=f"MuseScore sound profile to use (default: '{DEFAULT_SOUND_PROFILE}').",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"Timeout in seconds per score render (default: {DEFAULT_TIMEOUT_SECONDS}).",
    )

    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be a positive integer.")

    return RenderConfig(
        source_dir=args.source_dir,
        output_dir=args.output_dir,
        musescore_bin=args.musescore_bin,
        sound_profile=args.sound_profile,
        timeout_seconds=args.timeout,
        force=args.force,
        dry_run=args.dry_run,
        verbose=args.verbose,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point."""
    try:
        config = parse_args(argv)
        summary = run_pipeline(config)
        return 1 if summary.failed > 0 else 0
    except PreviewRendererError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
