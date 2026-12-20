# Silence cutter

![Timeline of a 12 second clip with three talking stretches and four cut silences, then the 5.9 second result, with the tool's output: verified ok.](figure.webp)

A practice project, not client work. There is no AI in it: it is plain code and ffmpeg.

Taking the pauses out of a recording is a few lines of ffmpeg. Knowing that the result is right is harder, and it is the part that matters, because a cut in the wrong place or sound that drifts away from the picture is easy to miss by eye. This tool cuts the silences out of a talking video, then measures the new file and fails loudly if something is off.

## What it does
1. Finds the silences with ffmpeg's `silencedetect`. By default, quieter than -35 dB for at least 0.6 seconds counts.
2. Plans the cuts. It keeps 0.15 seconds of silence on each side of a cut so speech is not clipped, and never cuts less than 0.1 seconds.
3. Snaps the kept stretches to whole frames and renders with ffmpeg.
4. Verifies the rendered file against the plan and lists every problem it finds.

The settings are refused if they would leave a silence behind: twice the padding must be shorter than the minimum silence. A file with no sound, a file that is all silence, and a variable frame rate file are refused as well.

## What the check looks at
1. The result has both picture and sound.
2. The picture size and frame rate are unchanged.
3. The length matches the plan within 0.15 seconds.
4. The picture and the sound are the same length.
5. No silence of the minimum length is left.
6. Every kept stretch looks like the original (frames compared 20, 50 and 80 percent of the way in).
7. Every kept stretch has the same sound level as the original, within 1.5 dB.

## Run it
Python 3.10 or newer and ffmpeg on the path.
```powershell
python silencecut.py in.mp4 out.mp4
python silencecut.py in.mp4 --dry-run     # show the plan, render nothing
python silencecut.py in.mp4 out.mp4 --json
python -m unittest                         # 38 tests, about a minute
```
The exit code is 1 when a check fails. `--noise`, `--min-silence` and `--pad` change the settings.

## What is tested
- 38 tests, all passing. They build a 12-second video with three talking stretches and four silences. Each stretch has its own grey level and its own volume, so a stretch that ends up in the wrong place changes both what the picture looks like and how loud it is.
- The planner is tested on its own: padding on both sides, silences at the start and end, a silence too short to cut, snapping to frames, and every second being either kept or cut.
- The verifier is tested by handing it wrong results: a missing last stretch, a silence that should have been cut, stretches in the wrong order, a different picture size, a different frame rate, no sound, sound running late by most of a second, sound that stops early and sound that is too quiet.
- Forty cuts in one run, and the failure cases: a missing file, a file that is not a video, and settings that cannot work.

## Limits
- The tests use a generated video with tones, not real recorded speech. In a noisy room, background noise above the threshold means no silence is found, so the threshold is a setting to tune.
- Variable frame rate files are refused instead of cut.
- It cuts silences only. It does not judge what is worth keeping.
