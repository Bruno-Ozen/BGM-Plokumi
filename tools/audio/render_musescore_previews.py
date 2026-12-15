
#!/usr/bin/env python3

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]

SOURCE_DIR = ROOT / "music" / "sources" / "arrangements"
OUTPUT_DIR = ROOT / "music" / "exports" / "musescore-previews"

DEFAULT_MUSESCORE_BIN = (
    Path.home()
    / "Documentos"
    / "MuseScore-Studio-4.7.8.AppImage"
)


def find_musescore() -> str:
    configured = os.environ.get("MUSESCORE_BIN")

    executable = Path(
        configured or str(DEFAULT_MUSESCORE_BIN)
    ).expanduser()

    if not executable.is_file():
        raise FileNotFoundError(
            f"MuseScore executable not found: {executable}"
        )

    executable = executable.resolve()

    result = subprocess.run(
        [str(executable), "--version"],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )

    version_output = result.stdout + result.stderr

    if not re.search(r"\b4\.\d+\.\d+\b", version_output):
        raise RuntimeError(
            "MuseScore Studio 4 is required. "
            f"Detected: {version_output.strip()}"
        )

    print(f"Using MuseScore: {version_output.strip()}")

    return str(executable)


def find_scores() -> list[Path]:
    extensions = {".mscx", ".mscz"}

    return sorted(
        path
        for path in SOURCE_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() in extensions
    )


def render_score(executable: str, source_file: Path) -> Path:
    relative_path = source_file.relative_to(SOURCE_DIR)

    output_file = (
        OUTPUT_DIR / relative_path
    ).with_suffix(".mp3")

    output_file.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary_file = output_file.with_name(
        f".{output_file.stem}.tmp.mp3"
    )

    command = [
        executable,
        "--sound-profile",
        "MuseScore Basic",
        "-o",
        str(temporary_file),
        str(source_file),
    ]

    print(f"Rendering: {relative_path}")

    environment = os.environ.copy()
    environment.setdefault("QT_QPA_PLATFORM", "offscreen")

    try:
        subprocess.run(
            command,
            check=True,
            timeout=600,
            env=environment,
        )

        if (
            not temporary_file.exists()
            or temporary_file.stat().st_size == 0
        ):
            raise RuntimeError(
                f"Invalid MP3 generated: {temporary_file}"
            )

        temporary_file.replace(output_file)

        print(f"Updated: {output_file.relative_to(ROOT)}")

        return output_file

    finally:
        if temporary_file.exists():
            temporary_file.unlink()


def remove_stale_previews(
    expected_files: set[Path],
) -> None:

    if not OUTPUT_DIR.exists():
        return

    for audio_file in OUTPUT_DIR.rglob("*.mp3"):
        if audio_file not in expected_files:
            print(f"Removing obsolete preview: {audio_file}")
            audio_file.unlink()


def main() -> int:
    try:
        if not SOURCE_DIR.exists():
            raise FileNotFoundError(
                f"Source directory not found: {SOURCE_DIR}"
            )

        executable = find_musescore()
        scores = find_scores()

        if not scores:
            raise RuntimeError(
                "No MuseScore .mscx or .mscz files were found."
            )

        print(f"Found {len(scores)} score(s).")

        expected_outputs = set()

        for score in scores:
            generated = render_score(
                executable,
                score,
            )

            expected_outputs.add(generated)

        remove_stale_previews(expected_outputs)

        print(
            f"Successfully updated {len(expected_outputs)} preview(s)."
        )

        return 0

    except (
        FileNotFoundError,
        RuntimeError,
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired,
    ) as error:

        print(f"ERROR: {error}", file=sys.stderr)

        return 1


if __name__ == "__main__":
    raise SystemExit(main())
