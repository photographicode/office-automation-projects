"""Word error rate, the usual way to score a transcript: (substitutions + deletions + insertions) / words in the reference.
Plain code, no model. Run `python wer.py` to run the self-test."""
import re


def words(text):
    text = text.lower().replace("’", "'")
    return re.sub(r"[^a-z' ]", " ", text).split()


def edits(ref, hyp):
    """Smallest number of word changes (substitute, delete, insert) that turns hyp into ref."""
    r, h = words(ref), words(hyp)
    prev = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        cur = [i]
        for j, hw in enumerate(h, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rw != hw)))
        prev = cur
    return prev[-1], len(r)


def wer(pairs):
    """pairs: list of (reference, hypothesis). Returns total errors / total reference words."""
    e = n = 0
    for ref, hyp in pairs:
        a, b = edits(ref, hyp)
        e += a; n += b
    return e / n if n else 0.0


if __name__ == "__main__":
    assert edits("the cat sat", "the cat sat") == (0, 3)
    assert edits("the cat sat", "the dog sat") == (1, 3)          # one substitution
    assert edits("the cat sat", "the sat") == (1, 3)              # one deletion
    assert edits("the cat sat", "the big cat sat") == (1, 3)      # one insertion
    assert edits("Hello, World!", "hello world") == (0, 2)        # case and punctuation do not count
    assert edits("it's fine", "it’s fine") == (0, 2)         # curly apostrophe
    assert abs(wer([("a b c d", "a b c d"), ("a b c d", "a x c")]) - 2 / 8) < 1e-9
    print("wer self-test ok")
