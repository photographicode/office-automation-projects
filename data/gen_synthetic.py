"""Synthetic dental EOBs and plan summaries with answer keys. ALL DATA IS MADE UP.
Self-initiated portfolio project. Not client work. No real patients, payers or providers.
Usage: python gen_synthetic.py [n_eob=200] [n_plan=150]   (seeded, repeatable)
Money is stored in integer cents. Dates are YYYY-MM-DD.
"""
import json, random, sys, pathlib

OUT = pathlib.Path(__file__).parent
SEED = 7
FIRST = ["Alex", "Jordan", "Sam", "Riley", "Casey", "Morgan", "Taylor", "Jamie", "Avery", "Quinn", "Drew", "Reese"]
LAST = ["Rivera", "Nguyen", "Okafor", "Lindqvist", "Patel", "Moreau", "Haddad", "Kowalski", "Tanaka", "Silva"]
PAYERS = ["Northwind Dental", "Bluebird Dental Plan", "Cedar Mutual Dental", "Summit Smile Benefits"]
PROVIDERS = ["Maple Street Dental (fictional)", "Harbor Family Dentistry (fictional)", "Lakeside Smiles (fictional)"]
# code, label, usual fee in dollars, category pct key
CDT = [("D0120", "periodic exam", 55, "prev"), ("D0150", "comprehensive exam", 95, "prev"),
       ("D0274", "four bitewing x-rays", 70, "prev"), ("D1110", "adult cleaning", 120, "prev"),
       ("D1206", "fluoride varnish", 40, "prev"), ("D2391", "one-surface filling", 210, "basic"),
       ("D2392", "two-surface filling", 280, "basic"), ("D7140", "simple extraction", 230, "basic"),
       ("D4341", "deep cleaning quadrant", 260, "basic"), ("D2740", "ceramic crown", 1200, "major"),
       ("D6240", "bridge pontic", 1100, "major")]
DENIALS = [("119", "annual maximum reached"), ("B5", "frequency limit exceeded"), ("N130", "not a covered service")]
ERRORS = ["line_math", "total_mismatch", "duplicate_line", "deposit_mismatch"]


def d(c):  # cents -> "$1,234.56"
    return f"${c/100:,.2f}"


def make_eob(i, rng):
    pcts = {"prev": 100, "basic": rng.choice([70, 80]), "major": rng.choice([50, 60])}
    ded_left = rng.choice([0, 5000])
    date = f"2026-{rng.randint(1,11):02d}-{rng.randint(1,28):02d}"
    lines = []
    for _ in range(rng.randint(1, 5)):
        code, label, fee, cat = rng.choice(CDT)
        billed = int(fee * 100 * rng.uniform(0.95, 1.15))
        allowed = int(billed * rng.uniform(0.6, 0.88))
        wo = billed - allowed
        denied = rng.random() < 0.08
        remark = ""
        if denied:
            carc, remark = rng.choice(DENIALS); remark = f"CARC {carc} {remark}"
            paid, ded = 0, 0
        else:
            ded = min(ded_left, allowed); ded_left -= ded
            paid = int((allowed - ded) * pcts[cat] / 100)
        lines.append(dict(code=code, tooth=rng.randint(1, 32) if cat != "prev" else None, billed=billed,
                          allowed=allowed, writeoff=wo, paid=paid, patient=allowed - paid, remark=remark))
    key = dict(id=f"EOB-{i:04d}", claim=f"C-{rng.randint(100000,999999)}", date=date, error="none", lines=lines)
    key["total_paid"] = sum(l["paid"] for l in lines)
    key["total_patient"] = sum(l["patient"] for l in lines)
    key["total_writeoff"] = sum(l["writeoff"] for l in lines)
    key["deposit"] = key["total_paid"]
    if rng.random() < 0.25:  # plant exactly one error
        e = rng.choice(ERRORS); key["error"] = e
        if e == "line_math":
            lines[0]["patient"] += rng.choice([500, 1000, 2500])
            key["total_patient"] = sum(l["patient"] for l in lines)
        elif e == "total_mismatch":
            key["total_paid"] += rng.choice([-2000, 1500, 4000])
        elif e == "duplicate_line":
            lines.append(dict(lines[0]))
            key["total_paid"] += lines[0]["paid"]; key["total_patient"] += lines[0]["patient"]
            key["total_writeoff"] += lines[0]["writeoff"]; key["deposit"] = key["total_paid"] - lines[0]["paid"]
        elif e == "deposit_mismatch":
            key["deposit"] = key["total_paid"] - rng.choice([1000, 3000])
    key["member"] = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
    key["payer"] = rng.choice(PAYERS); key["provider"] = rng.choice(PROVIDERS)
    return key, pcts


def render_eob(key, pcts, style):
    L = key["lines"]
    head = (f"{key['payer']} - EXPLANATION OF BENEFITS\nClaim {key['claim']} | Patient: {key['member']} | "
            f"Provider: {key['provider']} | Service date {key['date']}\n"
            f"Coverage: preventive {pcts['prev']}% / basic {pcts['basic']}% / major {pcts['major']}%\n")
    if style == 0:
        body = "CDT | Tooth | Billed | Allowed | Write-off | Ins paid | Patient owes | Remark\n" + "\n".join(
            f"{l['code']} | {l['tooth'] or '-'} | {d(l['billed'])} | {d(l['allowed'])} | {d(l['writeoff'])} | "
            f"{d(l['paid'])} | {d(l['patient'])} | {l['remark']}" for l in L)
    elif style == 1:
        body = "\n".join(
            f"Line {n}: procedure {l['code']}" + (f" on tooth #{l['tooth']}" if l['tooth'] else "") +
            f". Dentist charged {d(l['billed'])}; plan allows {d(l['allowed'])}; adjustment {d(l['writeoff'])}; "
            f"we paid {d(l['paid'])}; you owe {d(l['patient'])}. {l['remark']}" for n, l in enumerate(L, 1))
    else:
        body = "\n".join(
            f"{l['code']}  {d(l['billed'])}  ALLOWED {d(l['allowed'])}  ADJ {d(l['writeoff'])}  PD {d(l['paid'])}  "
            f"PT {d(l['patient'])}  {l['remark']}  T{l['tooth'] or 0}" for l in L)
    tail = (f"\nTOTAL PAID {d(key['total_paid'])} | TOTAL PATIENT {d(key['total_patient'])} | "
            f"TOTAL ADJUSTMENT {d(key['total_writeoff'])}\nPayment (EFT) received: {d(key['deposit'])}\n")
    return head + body + tail


def reconcile(doc):
    """Plain-code check (no AI). doc: lines[{code,billed,allowed,writeoff,paid,patient}], total_paid, deposit.
    Returns the list of problems found; empty list means it adds up."""
    p, ls = [], doc["lines"]
    for n, l in enumerate(ls):
        if l["billed"] != l["allowed"] + l["writeoff"]:
            p.append(f"line {n+1}: billed != allowed + writeoff")
        if l["allowed"] != l["paid"] + l["patient"]:
            p.append(f"line {n+1}: allowed != paid + patient")
    sig = [(l["code"], l.get("tooth"), l["billed"]) for l in ls]
    if len(sig) != len(set(sig)):
        p.append("duplicate line")
    if doc["total_paid"] != sum(l["paid"] for l in ls):
        p.append("total paid != sum of lines")
    if doc["total_patient"] != sum(l["patient"] for l in ls):
        p.append("total patient != sum of lines")
    if doc["total_writeoff"] != sum(l["writeoff"] for l in ls):
        p.append("total write-off != sum of lines")
    if doc["deposit"] != doc["total_paid"]:
        p.append("deposit != total paid")
    return p


PLAN_STYLES = [
    "Your plan: {t}. Each calendar year the plan pays up to {am}, and {used} is already used. "
    "Deductible {ded} ({dedmet}). Preventive care is covered at {pp}%, basic at {bp}%, major at {mp}%. "
    "Cleanings: {cl} per year. Major services have a {wait}-month waiting period.",
    "BENEFIT SUMMARY\nType: {t}\nAnnual max: {am} | Used YTD: {used}\nDeductible: {ded} | Status: {dedmet}\n"
    "Prev/Basic/Major: {pp}-{bp}-{mp}\nFrequency: {cl} cleanings/yr\nWaiting (major): {wait} mo",
    "Per the carrier call: it is a {t} plan. Max benefit per year is {am} and the patient has used {used}. "
    "Deductible is {ded}, {dedmet}. Coinsurance runs {pp} percent preventive, {bp} percent basic, {mp} percent major. "
    "Allowed {cl} cleanings a year; waiting period for major work is {wait} months.",
]


def make_plan(i, rng):
    k = dict(id=f"PLAN-{i:03d}", plan_type=rng.choice(["PPO", "HMO", "Indemnity"]),
             annual_max=rng.choice([100000, 150000, 200000, 250000]), deductible=rng.choice([0, 2500, 5000, 7500]),
             preventive_pct=100, basic_pct=rng.choice([70, 80, 90]), major_pct=rng.choice([40, 50, 60]),
             cleanings_per_year=rng.choice([1, 2, 3]), waiting_major_months=rng.choice([0, 6, 12]))
    k["used"] = rng.randrange(0, k["annual_max"], 2500)
    k["deductible_met"] = rng.random() < 0.5 if k["deductible"] else True
    return k


def render_plan(k, style):
    money = (lambda c: f"${c/100:,.0f}") if style != 2 else (lambda c: f"{c//100} dollars")
    t = {"PPO": "PPO", "HMO": "DHMO (HMO)", "Indemnity": "indemnity"}[k["plan_type"]]
    return PLAN_STYLES[style].format(
        t=t, am=money(k["annual_max"]), used=money(k["used"]), ded=money(k["deductible"]),
        dedmet="met" if k["deductible_met"] else "not met", pp=k["preventive_pct"], bp=k["basic_pct"],
        mp=k["major_pct"], cl=k["cleanings_per_year"], wait=k["waiting_major_months"])


def main():
    n_eob = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    n_plan = int(sys.argv[2]) if len(sys.argv) > 2 else 150
    rng = random.Random(SEED)
    (OUT / "eob").mkdir(exist_ok=True); (OUT / "plan").mkdir(exist_ok=True)
    keys, errs = [], {}
    for i in range(1, n_eob + 1):
        key, pcts = make_eob(i, rng)
        (OUT / "eob" / f"{key['id']}.txt").write_text(render_eob(key, pcts, rng.randrange(3)), encoding="utf-8")
        got = bool(reconcile(key))  # self-check: every planted error is caught, clean docs pass
        assert got == (key["error"] != "none"), (key["id"], key["error"], reconcile(key))
        keys.append(key); errs[key["error"]] = errs.get(key["error"], 0) + 1
    (OUT / "eob_key.jsonl").write_text("\n".join(json.dumps(k) for k in keys), encoding="utf-8")
    pk = []
    for i in range(1, n_plan + 1):
        k = make_plan(i, rng)
        (OUT / "plan" / f"{k['id']}.txt").write_text(render_plan(k, rng.randrange(3)), encoding="utf-8")
        pk.append(k)
    (OUT / "plan_key.jsonl").write_text("\n".join(json.dumps(k) for k in pk), encoding="utf-8")
    print(f"eob {n_eob} (errors: {errs}), plan {n_plan}; self-check passed")


if __name__ == "__main__":
    main()
