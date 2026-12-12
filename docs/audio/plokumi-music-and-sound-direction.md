# Plokumi — Music and Sound Direction

## Introduction

This document serves as a creative and technical reference for composing and producing the original soundtrack and sound effects for **Plokumi**. It brings together the intended musical identity, the adaptive soundtrack structure, the main sound-effect requirements, and the audio-production workflow.

Its purpose is to keep the game's audio coherent throughout development and to provide practical guidance while composing, arranging, exporting, and integrating assets. The musical ideas in this document are creative recommendations, not mandatory rules: they should guide experimentation rather than restrict the composition.

## 1. Creative Direction

The soundtrack should communicate movement, focus, construction, and the satisfaction of fitting pieces together. It should feel playful and energetic without becoming childish, irritating, or overly intense during long play sessions.

A useful starting point is a blend of **electronic jazz and modern chiptune**. This combination can give Plokumi a recognizable retro-inspired identity while leaving room for an original sound.

Suggested starting points for experimentation:

- **Tempo:** approximately 110–125 BPM.
- **Time signature:** 4/4.
- **Harmony:** bright progressions with seventh chords or other extended voicings.
- **Melody:** short, memorable phrases that remain pleasant when repeated.
- **Rhythm section:** a clear bass ostinato, light percussion, and controlled syncopation.
- **Sound palette:** synthesizers, electronic percussion, and selected acoustic or processed instruments.

These are starting points, not fixed specifications. The final tempo, harmony, instrumentation, and structure should serve the game feel and the composer's musical judgment.

## 2. Main Gameplay Theme

The main gameplay theme should be the musical identity players associate with Plokumi. It must remain comfortable during repeated play and should not become distracting when the player is concentrating.

Composition goals:

1. Establish a clear rhythmic pulse that supports the feeling of moving and placing blocks.
2. Introduce a short melodic motif that can be recognized after a few listens.
3. Use variation in accompaniment and instrumentation to sustain interest without constantly changing the core theme.
4. Design the ending and beginning to connect naturally, creating a seamless loop.
5. Test the loop repeatedly while playing; a track that sounds good once may become tiring after several minutes.

A loop of approximately one to two minutes is a reasonable initial target. The final duration should be determined by the material and by how naturally it loops.

## 3. Adaptive Music Layers

The gameplay soundtrack should be prepared as three synchronized layers. Each layer must work musically on its own and must be able to play alongside the others without timing or phase-related surprises.

### 3.1 Foundation

**Purpose:** provide the stable musical base for normal gameplay.

Suggested material:

- Main harmonic progression.
- Bass line or bass ostinato.
- Light percussion.
- The principal melodic motif, presented in a restrained form.

The Foundation layer must feel complete by itself. It should establish the identity of the track without relying on the other layers.

### 3.2 Momentum

**Purpose:** increase the sense of movement as gameplay becomes more demanding.

Suggested additions:

- A secondary melodic line.
- More active percussion.
- Arpeggios, rhythmic responses, or short countermelodies.
- Additional harmonic movement, while preserving the Foundation's structure.

Momentum should make the track feel more active, not stressful.

### 3.3 Intensity

**Purpose:** add energy during advanced or particularly demanding gameplay.

Suggested additions:

- More pronounced percussion.
- A busier complementary melody.
- Additional synthesizer textures.
- Stronger rhythmic accents and fills.

Intensity should feel like a natural escalation of the same composition, not like a different song suddenly starting.

### 3.4 Synchronization Requirements

For reliable layer switching:

- Keep every layer at the same tempo and time signature.
- Use the same start position and total duration for all stems.
- Keep loop points aligned to the same musical boundary.
- Avoid silence or extra count-in material at the beginning of individual stems.
- Make transitions at suitable musical boundaries whenever possible.
- Test every layer alone and in every intended combination.

The layers should be exported as separate audio stems. Their alignment must be preserved throughout export and integration so the game can activate or deactivate them without clicks, gaps, or timing shifts.

## 4. Sound Effects

Sound effects should reinforce player actions and provide clear feedback. They should be recognizable, brief, and consistent with the soundtrack's sound palette.

The initial sound-effect set should cover at least these twelve events:

| Event | Purpose |
|---|---|
| `menu_select` | Confirm a menu selection. |
| `block_move` | Confirm horizontal movement. |
| `block_rotate` | Confirm rotation. |
| `block_lock` | Signal that a piece has locked into place. |
| `soft_drop` | Provide feedback while the piece is moved down gradually. |
| `hard_drop` | Emphasize an immediate drop. |
| `line_clear_1` | Reward clearing one line. |
| `line_clear_2` | Reward clearing two lines. |
| `line_clear_3` | Reward clearing three lines. |
| `line_clear_4` | Emphasize clearing four lines. |
| `level_up` | Signal progression to a new level. |
| `game_over` | Communicate the end of the run. |

Use a mixture of short percussion, subtle noise, synthesizer tones, and processed acoustic sounds. Avoid using the exact same timbre for every action. Related actions should sound like members of the same audio family, while important events should remain easy to distinguish.

## 5. Music and Game States

The soundtrack should respond to the game's state without abrupt or distracting transitions.

### Gameplay

Use the adaptive layers to reflect the current intensity of play. Layer changes should preserve the musical pulse and remain synchronized.

### Pause

Reduce or filter the music instead of cutting it off abruptly. The player should clearly perceive that the game has paused while the soundtrack remains connected to the current musical state.

### Game Over

Move away from the active gameplay arrangement and provide a clear musical resolution. The transition should feel intentional rather than like an abrupt interruption.

### Return to Menu

Use a short, controlled transition back to the menu theme or menu audio state.

### Optional Combo Feature: `Oven Heat`

An optional combo mechanic, provisionally called **Oven Heat**, may temporarily introduce an extra musical element or layer as the player builds a combo. This is a polish feature, not a core audio requirement. It should only be implemented after the main soundtrack and essential sound effects are complete.

## 6. Unity Audio Integration Reference

The following names provide a consistent vocabulary for the audio implementation:

- `AudioCueSet`: centralized references to sound-effect cues.
- `GameAudioPlayer`: responsible for playing requested sound effects and audio cues.
- `MusicLayerController`: responsible for activating and deactivating synchronized music layers.
- `AudioMixer`: Unity's central audio-mixing asset.
- `Music` and `SFX`: suggested AudioMixer groups.
- `Normal`, `Paused`, and `GameOver`: suggested AudioMixer snapshots for the principal game states.

Expose separate music and sound-effect volume controls. Keep audio playback responsibilities separated from gameplay rules so that game systems request audio events without depending directly on audio implementation details.

## 7. Export and Asset Delivery

Use the following distinction between source material, previews, and final game assets:

- **Source projects:** editable MuseScore files (`.mscz` or `.mscx`) and any supporting project files.
- **MIDI exports:** useful for transferring notation and notes to other music-production tools. MIDI does not preserve the rendered sound of the score.
- **MP3 exports:** useful for listening to, reviewing, and sharing MuseScore-rendered previews.
- **OGG stems:** the preferred delivery format for the synchronized soundtrack layers intended for the game's runtime audio pipeline.
- **Sound effects:** export and name each effect consistently with its event, such as `block_rotate.ogg` or `line_clear_4.ogg`.

Keep the same tempo, duration, start position, and loop points across all stems. Listen to the exported files before importing them into Unity. Do not assume that a successful export guarantees that the loop or the sound balance is correct.

## 8. Production Workflow

1. Compose the Foundation layer and confirm that its loop works on its own.
2. Compose Momentum and Intensity as additions to the same musical structure.
3. Export the three layers separately and verify their synchronization.
4. Create the essential sound effects, beginning with the most frequent player actions.
5. Add progression and end-state sounds, including line clears, level up, and game over.
6. Review the complete audio set in context and adjust volume, frequency balance, and transitions.
7. Integrate the assets into Unity and test them during actual gameplay.

## 9. Scope and Schedule

The audio-production window in the project plan is **January 11–24, 2027**, with approximately **22 hours** allocated to this stage.

The planned feature freeze is **January 24, 2027**. At that point, prioritize a complete and reliable audio experience over additional complexity.

Fallback rule: if the soundtrack does not have at least one working loop and the three synchronized layers by January 24, use one polished gameplay loop and keep the essential sound effects. Do not delay the rest of the project to finish an ambitious adaptive soundtrack.

## 10. Completion Checklist

- [ ] The main gameplay theme has a seamless loop.
- [ ] Foundation works as a complete standalone layer.
- [ ] Momentum and Intensity are musically compatible with Foundation.
- [ ] All stems share the same tempo, start position, duration, and loop points.
- [ ] The twelve essential sound-effect events are covered.
- [ ] Pause, game-over, and menu transitions have been reviewed.
- [ ] Music and SFX volume can be adjusted independently.
- [ ] Exported files have been listened to and checked before Unity integration.
- [ ] The audio system has been tested during gameplay, not only in isolation.

---

**Document role:** creative and technical reference for Plokumi's original music and sound production.
