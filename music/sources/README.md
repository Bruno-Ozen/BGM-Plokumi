# Music Sources

This directory stores the editable musical source files for Plokumi.

Create and edit scores in MuseScore Studio, then save the project in the appropriate subdirectory. Use the uncompressed MuseScore format (`.mscx`) for source scores in this repository. It is XML-based and can be inspected and versioned as text.

## Directory Layout

- `guitar/` — guitar-only scores intended for MIDI export and further production.
- `arrangements/` — complete arrangements and compositions written for MuseScore's built-in instruments and playback sounds.

## Starting a New Score

1. Open MuseScore Studio and create a new score.
2. Add the instruments required for the composition.
3. Enter the notes, tempo, meter, dynamics, articulations, and other musical directions.
4. Use MuseScore's available playback sounds to review the arrangement.
5. Save the editable source as `.mscx` in the appropriate directory.

For a guitar MIDI export, keep a dedicated guitar-only score in `guitar/`. This avoids exporting unrelated instrumental staves when the intention is to produce a guitar MIDI track.

## Source File Naming

Use lowercase, descriptive, hyphen-separated names, for example:

- `gameplay-theme.mscx`
- `menu-theme.mscx`
- `guitar-theme.mscx`

Do not store rendered WAV or MP3 files here. Place production renders in `music/exports/`.
