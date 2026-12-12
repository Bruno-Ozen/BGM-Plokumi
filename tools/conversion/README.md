# Music Conversion Tools

This directory contains scripts that convert music source files into intermediate production formats.

## Guitar Score to MIDI

The planned Python utility is named `export_guitar_score_to_midi.py`.

Its purpose is to export a guitar-only MuseScore score (`.mscx`) as a MIDI file (`.mid`). Keep the input score limited to the guitar part when the MIDI is intended for guitar production. MuseScore's standard MIDI export exports the score's parts, so a full ensemble score may produce multiple tracks.

Example usage:

```bash
python3 tools/conversion/export_guitar_score_to_midi.py \
  music/sources/guitar/guitar-theme.mscx \
  music/intermediate/midi/guitar-theme.mid
```

### Requirements

- Python 3.
- MuseScore Studio installed.
- The MuseScore command-line executable (`musescore` or `mscore`) available in `PATH`.

### Conversion responsibility

The script should validate the input and output paths, invoke MuseScore in command-line conversion mode, report failures, and return a non-zero exit code when conversion fails. It should not perform audio production, mixing, or rendering to WAV.

The MIDI file is an intermediate musical-data file. It does not contain the rendered MuseScore instrument audio.
