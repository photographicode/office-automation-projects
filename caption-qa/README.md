# Caption quality checker

![Terminal output of the caption checker listing eleven of 22 findings in a 120 caption file, such as too short, too fast and line too long.](figure.webp)

A practice project, not client work. There is no AI in the checker itself: it is plain code.

Subtitles can be accurate and still unusable: lines too long for the screen, text that flashes by too fast to read, captions that overlap, or an audio track that is too quiet or too loud. This tool checks those things in an `.srt` file, and optionally checks the loudness of the video that goes with it. It is the layout half of caption quality. The accuracy half (did it hear the right words) is in [`../subtitle-wer`](../subtitle-wer).

## What it checks
The defaults follow commonly published streaming style guides. They are settings you can change, not rules of nature.

| Check | Default | Kind |
|---|---|---|
| Characters on one line | 42 | error |
| Lines in one caption | 2 | error |
| Reading speed, spaces and punctuation included, a line break counts as one space | 20 characters a second | error |
| Shortest time on screen | 833 ms (five sixths of a second) | error |
| Longest time on screen | 7 seconds | warning |
| Gap after the previous caption | 83 ms (about two frames) | warning |
| Overlap with the previous caption | none allowed | error |
| Empty text, end not after start, a block that cannot be read | none allowed | error |
| Caption numbers that skip, extra or trailing spaces | none | warning |
| Loudness of the media (with `--media`) | -16 LUFS ± 1, true peak at most -1 dBTP | error |

Times are whole milliseconds, so a caption at exactly 20 characters a second passes and one more character fails, with no rounding in between.

## Run it
Python 3.10 or newer. ffmpeg is only needed for the loudness check.
```powershell
python gen_fixtures.py                                 # rewrites fixtures/, same output every time
python -m unittest -v                                  # 28 tests, about 4 seconds (5 of them need ffmpeg)
python captionqa.py fixtures\planted.srt               # prints every issue and a summary, exit code 1 if any error
python captionqa.py my.srt --media my.mp4 --target -23 # broadcast loudness instead of -16
python captionqa.py my.srt --json
```

## What is tested
- An answer key, as with the payment statements. `fixtures/planted.srt` has 120 made-up captions with 22 planted defects, two of each of the 11 kinds, each built to break exactly one rule. The checker must report exactly those 22 on exactly those captions, and nothing on the 98 others. Seven other seeds give the same result, and a file with nothing planted gives no issues.
- Every limit, one step each side: 42 and 43 characters, exactly 20 characters a second and one character more, 833 and 832 ms, 83 and 82 ms of gap, and so on.
- Messy files: a byte-order mark, Windows line endings, dots instead of commas in times, short millisecond fields, a missing number, a garbage block, empty files, and an old Windows text encoding. A block that cannot be read becomes an issue and never a crash.
- Loudness on tones of a known level. A 997 Hz sine wave that peaks at P dBFS should measure about P minus 3.01 LUFS. Three tones are measured within 0.3 LU of that, and quiet, loud and in-range tones are judged correctly. A tone with the right loudness but a peak near full scale is flagged for the peak alone, silence is reported, and a text file renamed to `.wav` gives a clear error.
- I broke the checker on purpose ten times, one rule at a time (an off-by-one on each limit, the overlap rule, the numbering check, the loudness comparison, the peak check, the empty-text check). Each break made at least one test fail. The file was restored and compared byte for byte afterwards.

## A real file, and what it does and does not show
I ran it on two caption files I had downloaded from YouTube (not committed; they are other people's content). They are YouTube's automatic "roll-up" captions: every second cue is a 10 millisecond filler. For the first file (381 captions) the checker reports 952 issues, including 190 too-short cues, 380 too-fast cues and 380 tiny gaps. That is the correct answer by the rules above, and it is not a finding about caption quality in general. It shows the checker reads real files without crashing, and that a file like this is not ready to deliver as it is.

## Limits
- The numbers are style-guide defaults. A client or platform may use different ones.
- Reading speed counts characters with Python's `len`, which counts code points. For scripts where letters combine, such as Malayalam and Hindi, that is not the number of characters a reader sees, so the speed check will be off. I have not tested any non-English file.
- It checks layout and loudness only. It does not check spelling, translation, whether the captions match the audio in time, or line breaks that split a phrase badly.
- Only `.srt`. No WebVTT, ASS or frame-rate-aware timing.
- Loudness is measured with ffmpeg's `loudnorm` filter. I tested it on generated tones, not on real mixed programmes, and I did not compare it against a separate meter.
- The test files are made up, with short English sentences about video editing.
