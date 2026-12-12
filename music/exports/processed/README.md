# Processed Audio Exports

This directory stores audio renders that have undergone production work, such as editing, instrument programming, sound selection, processing, mixing, or mastering.

Each audio file should have a production record. Include the source score, any intermediate MIDI file, software and version numbers, instruments or sound libraries, processing performed, mix notes, export settings, and production date.

## Production Record Template

Copy and complete this template for each processed asset:

```markdown
### guitar-theme.wav

- Source score: `music/sources/guitar/guitar-theme.mscx`
- Intermediate file: `music/intermediate/midi/guitar-theme.mid`
- Production software: [Name and version]
- Instruments or sound libraries: [Names and versions]
- Processing: [Editing, effects, and processing performed]
- Mixing notes: [Relevant mix decisions]
- Export format: WAV
- Sample rate: [e.g. 44100 Hz]
- Bit depth: [e.g. 24-bit]
- Production date: [YYYY-MM-DD]
- Status: Processed
```

Only place a file here after it has received the intended production treatment. Files that are approved for the game should also be delivered to `music/exports/final/`.
