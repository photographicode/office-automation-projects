"""Transcribe the clips with faster-whisper on the CPU and score them against the script that was spoken.
python run.py [--model base]   ->  results.json and RESULTS.md"""
import argparse, json, pathlib, re, time
from wer import edits, wer

ROOT = pathlib.Path(__file__).resolve().parent


def main(model_name):
    from faster_whisper import WhisperModel
    sentences = [l.strip() for l in (ROOT / "sentences.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    rows = []
    for wav in sorted((ROOT / "clips").glob("*.wav")):
        idx, voice, rate = re.match(r"S(\d+)_(\w+)_r(\d+)", wav.stem).groups()
        ref = sentences[int(idx) - 1]
        t0 = time.time()
        segs, info = model.transcribe(str(wav), language="en", beam_size=5, vad_filter=False)
        hyp = " ".join(s.text.strip() for s in segs)
        e, n = edits(ref, hyp)
        rows.append(dict(clip=wav.name, voice=voice, rate=int(rate), errors=e, ref_words=n, secs=round(time.time() - t0, 1), ref=ref, hyp=hyp))
        print(wav.name, e, "/", n, flush=True)
    (ROOT / "results.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    write_report(rows, model_name)


def write_report(rows, model_name):
    def group(pred):
        sub = [(r["ref"], r["hyp"]) for r in rows if pred(r)]
        return f"{wer(sub) * 100:.1f}% over {sum(r['ref_words'] for r in rows if pred(r))} words"
    out = [f"# Subtitle accuracy (word error rate), model `{model_name}`, CPU\n",
           "Reference = the exact script that was spoken by Windows text-to-speech. **Synthetic speech is cleaner than a real person talking, so real clips will score worse.** No numbers, no accents, English only.\n",
           f"- All {len(rows)} clips: **{group(lambda r: True)}**"]
    for v in sorted({r["voice"] for r in rows}):
        for rt in sorted({r["rate"] for r in rows}):
            out.append(f"- voice {v}, speed {rt}: {group(lambda r, v=v, rt=rt: r['voice'] == v and r['rate'] == rt)}")
    out.append(f"- Clips transcribed with no error at all: {sum(1 for r in rows if r['errors'] == 0)} of {len(rows)}")
    out.append(f"- Average time per clip on CPU: {sum(r['secs'] for r in rows) / len(rows):.1f} s\n")
    worst = sorted(rows, key=lambda r: -r["errors"])[:5]
    out.append("## The 5 clips with the most mistakes (so you can judge them yourself)\n")
    for r in worst:
        out.append(f"**{r['clip']}** ({r['errors']} wrong of {r['ref_words']})\n- spoken: {r['ref']}\n- heard:  {r['hyp']}\n")
    (ROOT / "RESULTS.md").write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out[:8]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--model", default="base")
    main(ap.parse_args().model)
