"""Model bake-off on SYNTHETIC dental documents. Self-initiated portfolio project. Not client work.
python run_bakeoff.py --model qwen3:8b --task eob --n 30 [--offset 0] [--provider ollama|nvidia]
Models answer in JSON; scoring and the reconcile() check are plain code (no AI).
Results: results/<model>__<task>.jsonl (one line per document). Summary: python run_bakeoff.py --summary
"""
import argparse, json, os, pathlib, re, sys, time, urllib.error, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
DATA = ROOT.parent / "data"
RES = ROOT / "results"
sys.path.insert(0, str(DATA))
from gen_synthetic import reconcile  # noqa: E402

NUM = {"type": "number"}
EOB_SCHEMA = {"type": "object", "properties": {
    "lines": {"type": "array", "items": {"type": "object", "properties": {
        "code": {"type": "string"}, "tooth": {"type": ["integer", "null"]}, "billed": NUM, "allowed": NUM,
        "writeoff": NUM, "paid": NUM, "patient": NUM}, "required": ["code", "billed", "allowed", "writeoff", "paid", "patient"]}},
    "total_paid": NUM, "total_patient": NUM, "total_writeoff": NUM, "deposit": NUM},
    "required": ["lines", "total_paid", "total_patient", "total_writeoff", "deposit"]}
PLAN_SCHEMA = {"type": "object", "properties": {
    "plan_type": {"type": "string", "enum": ["PPO", "HMO", "Indemnity"]}, "annual_max": NUM, "used": NUM, "deductible": NUM,
    "deductible_met": {"type": "boolean"}, "preventive_pct": NUM, "basic_pct": NUM, "major_pct": NUM,
    "cleanings_per_year": NUM, "waiting_major_months": NUM},
    "required": ["plan_type", "annual_max", "used", "deductible", "deductible_met", "preventive_pct", "basic_pct",
                 "major_pct", "cleanings_per_year", "waiting_major_months"]}
PROMPTS = {
    "eob": "Extract every claim line from this fictional dental Explanation of Benefits. Copy the numbers exactly as printed, "
           "in dollars (e.g. 113.78). Keep line order. 'tooth' is null if none/0. Totals and the EFT deposit come from the printed "
           "totals, not from your own sums. Do not fix or recompute anything. Reply with JSON only.\n\n",
    "plan": "Extract the benefit fields from this fictional dental plan summary. Money in dollars. HMO/DHMO -> \"HMO\". "
            "Percentages as numbers (80). Reply with JSON only.\n\n"}
SCHEMA = {"eob": EOB_SCHEMA, "plan": PLAN_SCHEMA}


def post(url, body, headers=None, timeout=900):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def nvidia_key():
    k = os.environ.get("NVIDIA_API_KEY")
    if not k:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as h:
            k = winreg.QueryValueEx(h, "NVIDIA_API_KEY")[0]
    return k


def ask(provider, model, prompt, schema):
    if provider == "ollama":
        r = post("http://127.0.0.1:11434/api/chat", {"model": model, "stream": False, "think": False, "format": schema,
                 "options": {"temperature": 0, "num_ctx": 4096}, "messages": [{"role": "user", "content": prompt}]})
        return r["message"]["content"]
    r = post("https://integrate.api.nvidia.com/v1/chat/completions",
             {"model": model, "temperature": 0, "max_tokens": 2500, "chat_template_kwargs": {"enable_thinking": False},
              "messages": [{"role": "user", "content": prompt + "\n\nUse exactly this JSON schema (same key names):\n" + json.dumps(schema)}]},
             {"Authorization": "Bearer " + nvidia_key()})
    return r["choices"][0]["message"]["content"]


def parse_json(text):
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    m = re.search(r"\{.*\}", text, flags=re.S)
    return json.loads(m.group(0))


def cents(x):
    return None if x is None else int(round(float(x) * 100))


def norm_eob(o):
    L = [dict(code=str(l["code"]), tooth=(l.get("tooth") or None), billed=cents(l["billed"]), allowed=cents(l["allowed"]),
              writeoff=cents(l["writeoff"]), paid=cents(l["paid"]), patient=cents(l["patient"])) for l in o["lines"]]
    return dict(lines=L, total_paid=cents(o["total_paid"]), total_patient=cents(o["total_patient"]),
                total_writeoff=cents(o["total_writeoff"]), deposit=cents(o["deposit"]))


def score_eob(out, key):
    wrong, f_all = [], 0  # wrong = [field, expected, got]: lets a person tell a model miss from a scorer bug
    for i, kl in enumerate(key["lines"]):
        ol = out["lines"][i] if i < len(out["lines"]) else {}
        for f in ("code", "tooth", "billed", "allowed", "writeoff", "paid", "patient"):
            f_all += 1
            want = (kl.get(f) or None) if f == "tooth" else kl.get(f)  # a printed 0 is a real answer for money, only "no tooth" maps to None
            if ol.get(f) != want:
                wrong.append([f"line{i+1}.{f}", want, ol.get(f)])
    for f in ("total_paid", "total_patient", "total_writeoff", "deposit"):
        f_all += 1
        if out[f] != key[f]:
            wrong.append([f, key[f], out[f]])
    f_all += 1
    if len(out["lines"]) != len(key["lines"]):
        wrong.append(["line_count", len(key["lines"]), len(out["lines"])])
    f_ok = f_all - len(wrong)
    flagged = bool(reconcile(out))
    truth = key["error"] != "none"
    return dict(fields_ok=f_ok, fields_all=f_all, exact=f_ok == f_all, flagged=flagged, truth=truth, detect_ok=flagged == truth, wrong=wrong[:8])


def score_plan(out, key):
    f = ["plan_type", "annual_max", "used", "deductible", "deductible_met", "preventive_pct", "basic_pct", "major_pct",
         "cleanings_per_year", "waiting_major_months"]
    wrong = []
    for k in f:
        kv, ov = key[k], out.get(k)
        if k in ("annual_max", "used", "deductible"):
            ov = cents(ov)
        same = (ov == kv) or (isinstance(ov, (int, float)) and not isinstance(ov, bool) and float(ov) == float(kv))
        if not same:
            wrong.append([k, kv, ov])
    ok = len(f) - len(wrong)
    return dict(fields_ok=ok, fields_all=len(f), exact=ok == len(f), wrong=wrong)


def run(a):
    RES.mkdir(exist_ok=True)
    keys = [json.loads(l) for l in (DATA / f"{a.task}_key.jsonl").read_text(encoding="utf-8").splitlines()]
    keys = keys[a.offset:a.offset + a.n]
    path = RES / f"{a.model.replace('/', '_').replace(':', '-')}__{a.task}.jsonl"
    done = set()
    if path.exists():  # a line cut short by a crash is skipped, so that document is simply run again
        for l in path.read_text(encoding="utf-8").splitlines():
            try:
                done.add(json.loads(l)["id"])
            except (ValueError, KeyError):
                pass
    gap = 5.5 if a.provider == "nvidia" else 0  # <= 11 calls/min, under the API rate limit
    for key in keys:
        if key["id"] in done:
            continue
        text = (DATA / a.task / f"{key['id']}.txt").read_text(encoding="utf-8")
        t0 = time.time(); rec = dict(id=key["id"], model=a.model, task=a.task); raw = ""
        try:
            raw = ask(a.provider, a.model, PROMPTS[a.task] + text, SCHEMA[a.task])
            o = parse_json(raw)
            if a.task == "eob":
                rec.update(score_eob(norm_eob(o), key))
            else:
                rec.update(score_plan(o, key))
            rec["parse_ok"] = True
        except OSError as e:  # network, HTTP error, timeout or missing API key: not the model's fault, so record nothing and stop
            print(f"quota wall or provider down ({type(e).__name__} {getattr(e, 'code', '')}): stopping, nothing recorded"); break
        except Exception as e:  # an unreadable or wrong-shaped reply is a miss for the model, not a crash
            rec.update(parse_ok=False, exact=False, error=str(e)[:120], raw=(raw or "")[:300])

        rec["secs"] = round(time.time() - t0, 1)
        with path.open("a", encoding="utf-8") as fh:
            if fh.tell() and path.read_bytes()[-1:] != b"\n":
                fh.write("\n")  # a crash left half a line: start the new record on its own line
            fh.write(json.dumps(rec) + "\n")
        print(key["id"], rec.get("exact"), rec["secs"], flush=True)
        time.sleep(gap)


def summary():
    rows = []
    for p in sorted(RES.glob("*.jsonl")):
        R = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
        if not R:
            continue
        model, task = p.stem.split("__")
        ok = [r for r in R if r.get("parse_ok")]
        fa = sum(r.get("fields_all", 0) for r in ok); fo = sum(r.get("fields_ok", 0) for r in ok)
        line = f"| {model} | {task} | {len(R)} | {len(R)-len(ok)} | {(fo/fa*100 if fa else 0):.1f}% | {sum(1 for r in R if r.get('exact'))/len(R)*100:.0f}% | "
        if task == "eob":
            det = [r for r in ok]; line += f"{sum(r['detect_ok'] for r in det)}/{len(det)} | "
            line += f"{sum(1 for r in det if r['truth'] and not r['flagged'])} missed, {sum(1 for r in det if not r['truth'] and r['flagged'])} false alarms | "
        else:
            line += "- | - | "
        rows.append(line + f"{sum(r['secs'] for r in R)/len(R):.1f}s |")
    hdr = ("| Model | Task | Docs | Parse fails | Field accuracy | Docs fully right | Error detection | Detect misses | Avg time |\n"
           "|---|---|---|---|---|---|---|---|---|\n")
    out = hdr + "\n".join(rows)
    (ROOT / "RESULTS.md").write_text("# Bake-off results (synthetic data)\n\n" + out + "\n", encoding="utf-8")
    print(out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--model"); ap.add_argument("--task", choices=["eob", "plan"])
    ap.add_argument("--n", type=int, default=10); ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--provider", default="ollama", choices=["ollama", "nvidia"]); ap.add_argument("--summary", action="store_true")
    a = ap.parse_args()
    summary() if a.summary else run(a)
