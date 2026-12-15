# MuseScore Preview Renderer

Automated tool for generating demonstrative MP3 previews from MuseScore 4 arrangements in the **BGM-Plokumi** repository.

## Purpose

`render_musescore_previews.py` allows anyone browsing the repository to listen to a quick preview of each composition without opening MuseScore Studio manually.

> **Note:** The generated MP3 files are **demonstrative previews** rendered with MuseScore's default sound profile (`MuseScore Basic`). They are **not** the final in-game audio assets. Final production, mixing, and mastering are performed separately in a DAW.

## Directory Structure

The script recursively discovers all `.mscx` and `.mscz` files under `music/sources/arrangements/` and writes the corresponding `.mp3` files under `music/exports/musescore-previews/`, preserving the relative directory hierarchy:

```text
music/
├── sources/
│   └── arrangements/
│       └── kumiplok-main-theme/
│           └── kumiplok-main-theme.mscx
└── exports/
    └── musescore-previews/
        ├── .render-manifest.json
        └── kumiplok-main-theme/
            └── kumiplok-main-theme.mp3
```

Unrelated files inside `music/sources/arrangements/` (such as `audiosettings.json`, `score_style.mss`, or `README.md`) are ignored. If two source files map to the same output path (for example, `theme.mscx` and `theme.mscz` in the same directory), the script aborts with a clear collision error.

## MuseScore 4 Requirements

- **MuseScore Studio 4.x** is required (tested with `4.7.8` AppImage on Linux).
- Legacy **MuseScore 2.x** system packages (such as `/usr/bin/mscore`) are **not** supported and are explicitly rejected by version verification.
- On headless Linux environments (such as GitHub Actions `ubuntu-24.04`), MuseScore requires a virtual display via `xvfb-run`:

```bash
xvfb-run -a python3 tools/audio/render_musescore_previews.py
```

The script does not download, install, or configure MuseScore or `xvfb`; those are the responsibility of the local environment or CI workflow.

## Executable Resolution Priority

The script locates the MuseScore 4 executable in the following order:

1. `--musescore-bin` CLI argument
2. `MUSESCORE_BIN` environment variable
3. Default local AppImage path: `~/Documentos/MuseScore-Studio-4.7.8.AppImage`

## Running Locally

Standard incremental run:

```bash
python3 tools/audio/render_musescore_previews.py
```

Using a custom MuseScore 4 binary via environment variable or CLI flag:

```bash
MUSESCORE_BIN=/path/to/MuseScore-Studio-4.7.8.AppImage python3 tools/audio/render_musescore_previews.py
# or
python3 tools/audio/render_musescore_previews.py --musescore-bin /path/to/MuseScore-Studio-4.7.8.AppImage
```

### Common Options

- `--force`: Re-render all discovered scores even if their previews are up to date.
- `--dry-run`: Show which scores would be rendered, skipped, or removed without executing MuseScore or modifying files.
- `--verbose` (`-v`): Print detailed diagnostics, including the resolved binary path, exact MuseScore command, skip reasons, and captured MuseScore output.
- `--source-dir <path>`: Override the input arrangements directory.
- `--output-dir <path>`: Override the output previews directory.
- `--sound-profile <name>`: Override the MuseScore `--sound-profile` value (default: `MuseScore Basic`).
- `--timeout <seconds>`: Per-score rendering timeout in seconds (default: `600`).

## How Incremental Rendering Works

To avoid unnecessary re-renders across local machines and CI runners without relying on unreliable file modification timestamps, the script maintains an atomically written manifest at `music/exports/musescore-previews/.render-manifest.json`.

For each score, the manifest records:

- SHA-256 hash of the source `.mscx` / `.mscz` file
- MuseScore 4 version number
- Sound profile name
- Output relative path and file size

A score is skipped only when its target `.mp3` exists, is non-empty, has a valid MP3 header (`ID3` or MPEG frame sync), and matches all recorded manifest attributes. Otherwise, it is rendered to a temporary file and atomically moved into place upon success. Stale `.mp3` previews whose source scores were removed are automatically cleaned up.

## Running the Unit Tests

The test suite uses Python's built-in `unittest` module with mocked MuseScore subprocess calls (no MuseScore installation required):

```bash
python3 -m unittest discover -s tests/tools -v
```
