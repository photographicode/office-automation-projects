"""Resumable overnight runner for the bake-off. Needs no interactive session (plain Python + local Ollama + free NVIDIA API).
python overnight_runner.py [--lane local|cloud|all]
Safe to start twice: a lock file (with the process id) stops a second copy of the same lane, and
run_bakeoff.py skips documents that already have a result, so a restart continues where it stopped.
Self-initiated portfolio project. Synthetic data only.
"""
import argparse, datetime, json, os, pathlib, subprocess, sys, time, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
LOG = ROOT / "logs" / "overnight.log"
NEMO = "nvidia/nemotron-3.5-lightning-30b-a3b"  # Ultra was DEGRADED on NVIDIA's side on 19 Dec; it is tried last
SUPER = "nvidia/nemotron-3.5-super-vl-120b-a12b"
ULTRA = "nvidia/nemotron-3-ultra-550b-a55b"
# (provider, model, task, number of docs). Cheap and fast first so some results exist early.
LOCAL = [("ollama", "qwen3.5:2b", "plan", 150), ("ollama", "qwen3.5:2b", "eob", 60),  # 57 s per statement on this GPU, so 60 not 200
         ("ollama", "qwen3:8b", "plan", 150), ("ollama", "qwen3:8b", "eob", 100),
         ("ollama", "qwen3.5:35b-a3b", "plan", 30), ("ollama", "qwen3.5:35b-a3b", "eob", 30)]
# Statements raised to 100 each on 20 Dec (the first 50 had only 15 planted mistakes). New calls only: finished rows are skipped.
CLOUD = [("nvidia", NEMO, "plan", 50), ("nvidia", NEMO, "eob", 100), ("nvidia", SUPER, "plan", 40),
         ("nvidia", SUPER, "eob", 100), ("nvidia", ULTRA, "plan", 30), ("nvidia", ULTRA, "eob", 30)]  # <= 350 calls, cap is 1,500/day


def log(msg):
    LOG.parent.mkdir(exist_ok=True)
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def alive(pid):
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    return str(pid) in out


def lock(lane):
    p = ROOT / "logs" / f"lane-{lane}.lock"
    p.parent.mkdir(exist_ok=True)
    if p.exists():
        try:
            if alive(int(p.read_text().strip())):
                return None
        except ValueError:
            pass
    p.write_text(str(os.getpid()))
    return p


def ollama_up():
    for _ in range(30):
        try:
            urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=5)
            return True
        except Exception:
            subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(10)
    return False


def done(model, task):
    f = ROOT / "results" / f"{model.replace('/', '_').replace(':', '-')}__{task}.jsonl"
    return len(f.read_text().splitlines()) if f.exists() else 0


def lane(name, queue):
    lk = lock(name)
    if lk is None:
        log(f"lane {name}: already running, exiting")
        return
    try:
        for prov, model, task, n in queue:
            if done(model, task) >= n:
                continue
            if prov == "ollama" and not ollama_up():
                log("ollama not reachable, giving up this lane"); return
            log(f"START {model} {task} n={n} (have {done(model, task)})")
            r = subprocess.run([sys.executable, str(ROOT / "run_bakeoff.py"), "--model", model, "--task", task,
                                "--n", str(n), "--provider", prov], cwd=ROOT, capture_output=True, text=True)
            log(f"END {model} {task} rc={r.returncode} now={done(model, task)}" + (" QUOTA/ERROR: " + r.stdout[-200:] if "quota wall" in r.stdout else ""))
            if "quota wall" in r.stdout:
                log("quota wall: stopping this lane, no workaround"); return
    finally:
        lk.unlink(missing_ok=True)
        subprocess.run([sys.executable, str(ROOT / "run_bakeoff.py"), "--summary"], cwd=ROOT, capture_output=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--lane", default="all", choices=["local", "cloud", "all"])
    a = ap.parse_args()
    if a.lane == "all":
        procs = [subprocess.Popen([sys.executable, __file__, "--lane", x]) for x in ("local", "cloud")]
        [p.wait() for p in procs]
    else:
        lane(a.lane, LOCAL if a.lane == "local" else CLOUD)
    log("runner finished")
