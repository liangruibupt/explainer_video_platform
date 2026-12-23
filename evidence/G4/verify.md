# G4 verify

Re-run: `cd server && python -m app.film audio` then the verify commands from `.pipeline/config.json`
(full output with exit codes in `commands.log`; 143 tests pass).

## Track
- Library key `guqin`: 秋风词 (Qiu Feng Ci), guqin solo, source archive.org/details/QiuFengCi.
- Licence: Public domain (dedicated by the uploader, Internet Archive 2006).
- It is the only track in `music/library.json`, and it is ambient/calm rather than epic. Fitted 107.9 s -> 90 s by
  `music_fit.plan`: seam at 45.35 s, tail from 62.53 s, both sides on an onset.

## Cuts before / after snapping (window ±0.75 s, nearest onset)
| cut | id | before | after |
|---|---|---|---|
| boundary | ch1\|ch2 | 15.000 | 15.116 |
| transition mid | ch1\|ch2 | 15.500 | 15.790 |
| boundary | ch2\|ch3 | 30.000 | 29.861 |
| transition mid | ch2\|ch3 | 30.500 | 30.836 |
| boundary | ch3\|ch4 | 45.000 | 45.047 |
| transition mid | ch3\|ch4 | 45.250 | 45.279 |
| boundary | ch4\|ch5 | 60.000 | 60.070 |
| transition mid | ch4\|ch5 | 60.500 | 60.581 |
| boundary | ch5\|ch6 | 75.000 | 74.861 |
| transition mid | ch5\|ch6 | 75.500 | 75.604 |

All 10 snapped. A transition starts at its chapter boundary, so its midpoint is boundary + duration/2.
Film start and end are fixed, so the total stays 90.0 s.

## Mix
- `mix.wav`: 90.00 s, 48 kHz stereo, measured **-16.1 LUFS** (ebur128; target -16). Two-pass `loudnorm`
  (analysis pass, then linear gain), TP -1.5.
- AI shot audio: -10 dB under the bed, 0.3 s fades, placed at the shot's timeline start; clips are read from
  `$EVP_FILM_HOME/clips/<shot id>.mp4`, and clips with no audio stream or no file are skipped.
- Waveform with onsets (grey), cuts before (red, top) and after (green, bottom): `waveform.png` (`waveform.py`).

## Asserted
- Unit tests (`server/tests/film/test_audio.py`): snapping stays within ±0.75 s, ordered, inside (0, 90), chapter
  lengths still sum to 90; ffmpeg mix command for music only and with ducked/placed clips; analysis/linear loudnorm.
- CLI run on the real track: mix is 90.00 s, -16.1 LUFS.
- CLI run with two synthetic pink-noise clips at ch3-s1 and ch4-s1 (scratch home): mix is 90.00 s, -16.1 LUFS, both clips mixed.

## Not covered
- No real AI clips exist yet (Foundry video shots), so mixing real native audio was only exercised with synthetic clips.
- The clip path convention `clips/<shot id>.mp4` is my choice; align it with whichever issue writes the clips.
- Shot-level timeline positions use the original timeline, not the snapped cuts (snapped cut list is in `cuts.json`).
- The snapped cuts are not yet consumed by `assemble`.
