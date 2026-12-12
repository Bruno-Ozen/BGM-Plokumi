# Intermediate MIDI Files

This directory stores MIDI files generated from the editable MuseScore sources.

MIDI files are intermediate production assets. They contain musical event data such as notes, timing, and supported performance information; they are not audio recordings and do not embed the rendered sound of MuseScore's instruments.

Use the conversion utility in `tools/conversion/` to generate guitar MIDI files. Keep filenames aligned with their source scores so that the relationship between source and export is easy to identify.

Example:

```text
music/intermediate/midi/guitar-theme.mid
```

After importing a MIDI file into the audio production environment, export the resulting audio to `music/exports/processed/` and document the production process there.
