# Tracker semantics

What an implementer or agent must know about ProTracker data. Taken from the source at the fork point.

## Song

- 31 samples (1-31; sample 0 in a cell means "no sample"), 4 channels, up to 100 patterns (0-99) of 64 rows.
- The order list has 128 slots, of which the first `songLength` (1-128) play. After the last one the song starts again from position 0.
- Song name: 20 characters. Sample names: 22. Printable ASCII; `loadSample()` uses only 21 for file names.
- Channels 1 and 4 are left, 2 and 3 right (Amiga), narrowed by the stereo setting (default 20 %).

## Cell

`note_t` = period, sample, command (0-F), parameter (00-FF). The pitch is stored as an Amiga **period**, not as a note. Lower period means higher pitch.

| | C | C# | D | D# | E | F | F# | G | G# | A | A# | B |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 856 | 808 | 762 | 720 | 678 | 640 | 604 | 570 | 538 | 508 | 480 | 453 |
| 2 | 428 | 404 | 381 | 360 | 339 | 320 | 302 | 285 | 269 | 254 | 240 | 226 |
| 3 | 214 | 202 | 190 | 180 | 170 | 160 | 151 | 143 | 135 | 127 | 120 | 113 |

- Only these 36 notes can be entered. Loaded files may hold other periods; the GUI shows them as `???`. Reads must return the raw period, and writes must not alter untouched cells.
- Sample rate = 3546895 / period Hz, so C-3 is 16574 Hz. The sounding pitch depends on the sample: a 32-byte cycle at C-3 sounds at 518 Hz.
- Patterns hold finetune-0 periods. The replayer applies the sample's finetune.
- A cell with a period but sample 0 plays the channel's previous sample. A sample number without a period resets volume and changes sample settings.

## Samples

- Signed 8-bit mono, even length. Maximum 65534 bytes, or 131070 when `64K_LIMIT=FALSE`.
- Volume 0-64. Finetune 0-15, meaning 0..+7, -8..-1. Loop length 2 with start 0 means no loop.
- All sample data lives in one buffer with a fixed slot per sample (`offset`), so slots never move.
- For samples without a loop the first two bytes are zeroed on load and save, to avoid a beep.
- **Playback can change sample data.** `EFx` (invert loop), and `E8x` when `ENABLE_E8X` is on, write into the sample from the audio thread. Saving afterwards saves the altered data. The song is not marked as modified.

## Timing

- Rows last `speed` ticks (`F01`-`F1F`, default 6). Tick rate is set by tempo (`F20`-`FFF`, default 125 = 50 Hz). In VBlank mode every `Fxx` sets speed.
- `F00` stops the song. `Bxx` jumps to order xx. `Dxx` breaks to row xx **in decimal digits**: `D32` is row 32. Rows above 63 become 0.
- `E6x` loops within a pattern, `EEx` delays by whole rows. With `Bxx` or `Dxx` in the same row, in any channel, **the row jumped to is skipped**; with `E6x`, the loop is counted during the delay too and may never end. A tempo change takes effect one tick late.
- **Speed and tempo are not reset** when the song starts again or by PLAY; only loading and rendering start at 6 and 125. A song that changes them should set them in its first row.
- `3xx` on a silent channel and `EDx` with x not below the speed give no sound.
- The replayer runs ahead of what is heard by about one audio buffer (1024 frames, 21 ms at 48 kHz), and `song->row` is already the next row. `currRow`, `currPos` and `currPattern` are the displayed ones.

## Saving

- The number of patterns written is the highest number found in **all 128** order slots, plus one. **Patterns above that are silently lost**, so an agent composing in unused patterns must be warned.
- 64 patterns or fewer gives signature `M.K.`, otherwise `M!K!`.
- Exact file size: 1084 + 1024 × patterns + the sum of sample lengths.
- Not saved: mutes, position-editor pattern names, LED filter, timing mode, start tempo.

## Loading

- Resets position, mutes, LED filter, timing mode (CIA), speed 6 and tempo 125.
- Accepts 31-sample files up to 4 channels, 15-sample files, and PowerPacker or XPK packed files. Files from other trackers are converted, so a load/save round trip is byte-identical only for clean ProTracker files.

## WAV rendering

- Always starts at position 0, speed 6, tempo 125, and ends when a row would repeat or the song wraps, times the loop count.
- 16-bit stereo at `MOD2WAVFREQUENCY` (default 44100 Hz). **Mutes, stereo setting, Amiga model and LED filter affect the result.**
- Stops playback and leaves the tracker idle.
