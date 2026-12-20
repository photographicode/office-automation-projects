# Subtitle accuracy check (word error rate)

![A word error rate of 2.6% over 684 words, with bars for two synthetic voices at two speeds, and a spoken and a heard sentence with the differing words marked.](figure.webp)

A practice project. It answers one question with a number: how many words does a speech-to-text tool get wrong?

## How it works
1. `sentences.txt` holds 12 plain sentences about video editing and live streaming. They are the **reference**: the exact words that are spoken.
2. `make_clips.ps1` has the two English voices that come with Windows read each sentence at a normal and a faster speed. That is 48 short audio clips.
3. `run.py` transcribes every clip with `faster-whisper` (the `base` model, on the CPU) and counts the word changes needed to get from what it heard to what was said. `wer.py` does the counting and has its own self-test.
4. `RESULTS.md` shows the totals and the five worst clips with both texts side by side, so you can judge each one yourself.

## Result (one run, this machine)
The word error rate was 2.6% over 684 words, and 35 of the 48 clips had no mistake at all. By voice and speed: Zira 1.2% normal and 2.3% fast, Hazel 3.5% at both speeds.

Look at the worst clips before you trust the number. Most of the "mistakes" are not mis-hearings: the tool writes "normalize" where my reference says "normalise", and once writes "across" for "a cross". The score counts those as errors. A person reading the subtitles would barely notice.

## What this does not tell you
- The speech is computer-made. It is much cleaner than a real person talking, so real clips will score worse. This is a sanity check that the pipeline and the scoring work, not a claim about real recordings.
- English only. No Malayalam, Hindi or Tamil, which is where subtitle tools usually struggle and where my own subtitle app is meant to help. For that I need clips and transcripts checked by a native speaker, and I do not have them yet.
- No numbers, names or accents were tested, and no noise.
- One run, one model, 12 sentences. Treat it as a first measurement.

## Run it
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install faster-whisper
python wer.py                                           # self-test
powershell -File make_clips.ps1                         # 48 clips
.\.venv\Scripts\python.exe run.py --model base          # writes results.json and RESULTS.md
```

