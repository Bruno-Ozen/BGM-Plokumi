# DAW Previews

Place finished DAW-produced MP3 previews (recommended: 128–192 kbps) in this directory, mirroring the arrangement folder and filename from `music/sources/arrangements/`:

```text
music/exports/daw-previews/
└── kumiplok-main-theme/
    └── kumiplok-main-theme.mp3
```

When pushed to `main`, the GitHub Actions workflow automatically syncs these files into `docs/audio/daw/` and enables the **DAW Preview** button alongside the **MuseScore Preview** button in the GitHub Pages player.
