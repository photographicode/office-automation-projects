# Subtitle accuracy (word error rate), model `base`, CPU

Reference = the exact script that was spoken by Windows text-to-speech. **Synthetic speech is cleaner than a real person talking, so real clips will score worse.** No numbers, no accents, English only.

- All 48 clips: **2.6% over 684 words**
- voice hazel, speed 0: 3.5% over 171 words
- voice hazel, speed 3: 3.5% over 171 words
- voice zira, speed 0: 1.2% over 171 words
- voice zira, speed 3: 2.3% over 171 words
- Clips transcribed with no error at all: 35 of 48
- Average time per clip on CPU: 1.7 s

## The 5 clips with the most mistakes (so you can judge them yourself)

**S04_hazel_r0.wav** (2 wrong of 15)
- spoken: Remember to normalise the audio levels so the music does not drown out the speaker.
- heard:  Remember to normalize the audio level so the music does not drown out the speaker.

**S04_hazel_r3.wav** (2 wrong of 15)
- spoken: Remember to normalise the audio levels so the music does not drown out the speaker.
- heard:  Remember to normalize the audio level so the music does not drown out the speaker.

**S04_zira_r3.wav** (2 wrong of 15)
- spoken: Remember to normalise the audio levels so the music does not drown out the speaker.
- heard:  Remember to normalize the audio level so the music does not drown out the speaker.

**S05_hazel_r0.wav** (2 wrong of 15)
- spoken: The editor trimmed the clip, added a cross dissolve, and rendered the final version overnight.
- heard:  The editor trimmed the clip, added across dissolve and rendered the final version overnight.

**S05_hazel_r3.wav** (2 wrong of 15)
- spoken: The editor trimmed the clip, added a cross dissolve, and rendered the final version overnight.
- heard:  The editor trimmed the clip, added across dissolve, and rendered the final version overnight.
