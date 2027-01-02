"""Which command comes out of what each model heard. Reads heard-*.jsonl, writes result.md."""
import ast, collections, json, os, re, statistics
from datetime import datetime
from pathlib import Path

from jarvis.core.pipeline import RouteRequest, route
from jarvis.tools.data.units import unit_of
from jarvis.tools.system.arithmetic import evaluate
from jarvis.tools.system.reminders import parse_at
from tests.conftest import fake_apps
from tests.meant import APPS

STAGES = ["exact_phrase", "arithmetic", "follow_up", "template", "agent"]
NOW = datetime(2027, 1, 4, 3, 1)
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "x x twenty thirty forty fifty sixty seventy eighty ninety".split()


def number(n):
    n = int(n)
    if n < 20: return [ONES[n]]
    if n < 100: return [TENS[n // 10], *([ONES[n % 10]] if n % 10 else [])]
    if n < 1000: return [ONES[n // 100], "hundred", *(number(n % 100) if n % 100 else [])]
    return list(str(n))


def words(text):
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text.casefold().replace("%", " percent ").replace("$", " dollars "))
    text = re.sub(r"(\d)\.(\d)", r"\1 point \2", text)
    text = re.sub(r"\b([ap])\.?\s?m\b\.?", r"\1m", text)
    text = re.sub(r"(?<=\d)(?=[a-z])|(?<=[a-z])(?=\d)", " ", text)
    out = []
    for w in re.findall(r"[a-z']+|\d+", text):
        out += number(w) if w.isdigit() else [w.replace("'", "")]
    return [w for w in out if w != "and"]


def wer(a, b):
    a, b = words(a), words(b); row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
    return row[-1], max(1, len(a))


def done(name, args):
    """What would happen, in a form that can be compared."""
    try:
        if name == "set_timer": return "timer", round(60 * float(args.get("minutes") or 0) + float(args.get("seconds") or 0))
        if name == "set_reminder" and args.get("at"):
            at = parse_at(args["at"], NOW); return "alarm", at.hour, at.minute, str(args.get("message", "")).casefold()
        if name == "calculate": return "sum", round(evaluate(args["expression"]), 6)
        if name == "convert_units": return "units", round(float(args["amount"]), 2), str(unit_of(args["from_unit"])), str(unit_of(args["to_unit"]))
    except Exception as exc: return name, repr(exc)[:60]
    return name, json.dumps(args, sort_keys=True, default=str).casefold().replace(".", "").replace(",", "")


def wanted(meant):
    m = ast.literal_eval(meant); s = m["slots"]
    if m["intent"] == "SetTimer": return "timer", int(s["hours"]) * 3600 + int(s["minutes"]) * 60 + int(s["seconds"])
    if m["intent"] == "SetAlarm":
        hour = int(s["alarm_hour"]) % 12 + (12 if str(s["am_or_pm"]).upper() == "PM" else 0)
        return "alarm", hour if str(s["am_or_pm"]).upper() in ("AM", "PM") else int(s["alarm_hour"]), int(s["alarm_minute"]), "alarm"
    if m["intent"] == "SimpleMath":
        op = {"plus": "+", "minus": "-", "times": "*", "divided by": "/"}.get(s["op"].strip(), s["op"])
        return "sum", round(evaluate(f"{s['number1']} {op} {s['number2']}"), 6)
    return "units", round(float(s["amount"]), 2), str(unit_of(s["unit1"])), str(unit_of(s["unit2"]))


async def test_understood(make_app):
    h = make_app(); cfg, services = h.app.settings.apps, h.app.services
    services.apps = fake_apps(*APPS, aliases=cfg.aliases, process_names=cfg.process_names, sounds_like=cfg.sounds_like)
    services.reminders.clock = lambda: NOW.timestamp()
    seen = {}
    async def what(text):
        if text not in seen:
            h.app.agent.moment.__init__()
            try: found, _ = await route(RouteRequest(text, h.app.registry, services, moment=h.app.agent.moment), STAGES, 20000)
            except Exception as exc: found = None; print("ROUTE", text, repr(exc))
            if found is None: seen[text] = None
            elif found.meant: seen[text] = tuple(done(n, a) for n, a in found.meant.calls) or (("says", str(getattr(found.meant, "question", "") or getattr(found.meant, "note", "") or found.stage)),)
            else: seen[text] = (done(found.name, json.loads(found.arguments)),)
        return seen[text]
    extra = []
    rows = [json.loads(line) for p in sorted(Path(os.environ["HEARD"]).rglob("heard-*.jsonl")) for line in p.read_text("utf-8").splitlines()]
    # names and dictation first: no commands to compare
    plain = collections.defaultdict(lambda: collections.Counter()); times = collections.defaultdict(list); off = collections.defaultdict(list)
    for r in [r for r in rows if r["kind"] in ("names", "nptel", "libri")]:
        key = (r["kind"], r["model"]); times[key].append(r["ms"]); plain[key]["clips"] += 1
        if r["kind"] == "names":
            plain[key][r["end"]] += 1
            if r["end"] != "right": off[key].append(f"{r['who']} {r['end']}: {r['said']} | {r['heard']}")
        else:
            e, n = wer(r["said"], r["heard"]); plain[key]["errors"] += e; plain[key]["words"] += n
            if e: off[key].append(f"{e}/{n}: {r['said'][:170]} | {r['heard'][:170]}")
    for key, c in sorted(plain.items()):
        t = sorted(times[key]); about = f"{100 * c['errors'] / c['words']:.1f}% words wrong" if c["words"] else ", ".join(f"{n} {w}" for w, n in c.most_common() if w != "clips")
        extra.append(f"{key[0]} {key[1]} ({c['clips']}): {about}; middle {statistics.median(t):.0f} ms, slowest in 20 {t[int(len(t) * .95)]} ms")
    for key, lines in off.items():
        Path(f"off-{key[0]}-{key[1]}.md").write_text("\n".join(lines[:60]), "utf-8")
    rows = [r for r in rows if r["kind"] not in ("names", "nptel", "libri")]
    # both ears: the quick one, and Whisper when no rule knows what it heard
    pairs = collections.defaultdict(dict)
    for r in rows: pairs[(r["kind"], r["id"])][r["model"]] = r
    for pair in pairs.values():
        if len(pair) < 2: continue
        q, j = pair["quick"], pair["jarvis"]; ruled = await what(q["heard"]) if q["heard"].strip() else None
        whisper = await what(j["heard"]) if j["heard"].strip() else None
        for name, ask in (("quick then whisper", ruled is None), ("whisper if unsure .1", ruled is None and q["sure"] < -.1), ("whisper if unsure .2", ruled is None and q["sure"] < -.2), ("whisper if unsure .4", ruled is None and q["sure"] < -.4)):
            take = j if ask and whisper is not None else q
            rows.append({**take, "model": name, "ms": q["ms"] + (j["ms"] if ask else 0)})
        rows.append({**(q if whisper is None else j), "model": "whisper then quick", "ms": j["ms"] + (q["ms"] if whisper is None else 0)})
    table, gaps, misses = collections.defaultdict(lambda: collections.Counter()), collections.Counter(), collections.defaultdict(list)
    ms = collections.defaultdict(list); who = collections.defaultdict(collections.Counter)
    for r in rows:
        key = (r["kind"], r["model"]); got, typed = await what(r["heard"]) if r["heard"].strip() else None, await what(r["said"])
        want = (wanted(r["meant"]),) if r["meant"] else typed
        t = table[key]; e, n = wer(r["said"], r["heard"]); t["errors"] += e; t["words"] += n; t["clips"] += 1; ms[key].append(r["ms"])
        if r["meant"] and typed != want: gaps[(r["said"], str(typed)[:110])] += 1
        if want is None:  # no rule for it: the model gets it, so only the words count
            t["asked"] += 1; t["asked same"] += words(r["said"]) == words(r["heard"]); t["asked ruled"] += got is not None
            continue
        t["rule"] += 1; state = "right" if got == want else "nothing" if got is None else "other"; t[state] += 1
        who[(r["kind"], r["who"])][r["model"]] += state == "right"; who[(r["kind"], r["who"])]["n " + r["model"]] += 1
        if state != "right": misses[key].append(f"{r['who']}: {r['said']} | {r['heard']} | {state}{' ' + str(got)[:90] if state == 'other' else ''}")
    out = ["| Clips | Model | Words wrong | Right command | To the model instead | Another command | Middle time | Slowest in 20 |", "|---|---|---|---|---|---|---|---|"]
    for key, t in sorted(table.items()):
        times = sorted(ms[key]); n = max(1, t["rule"])
        out.append(f"| {key[0]} ({t['clips']}) | {key[1]} | {100 * t['errors'] / t['words']:.1f}% | {t['right']} of {t['rule']} ({100 * t['right'] / n:.1f}%) | {t['nothing']} | {t['other']} | {statistics.median(times):.0f} ms | {times[int(len(times) * .95)]} ms |")
    out += ["", "No rule for it (the language model decides): same words / all / a rule took it", ""] + [f"{k[0]} {k[1]}: {t['asked same']} / {t['asked']} / {t['asked ruled']}" for k, t in sorted(table.items()) if t["asked"]]
    out = extra + [""] + out
    out += ["", "By speaker, right of all", ""] + [f"{k[0]} {k[1]}: " + ", ".join(f"{m} {c[m]}/{c['n ' + m]}" for m in sorted({x[2:] for x in c if x.startswith('n ')})) for k, c in sorted(who.items())]
    Path("result.md").write_text("\n".join(out), "utf-8")
    Path("gaps.md").write_text("\n".join(f"{k[0]} | {k[1]}" for k, _ in gaps.most_common(150)), "utf-8")
    for key, lines in misses.items():
        Path(f"miss-{key[0].split()[0]}-{key[1]}.md").write_text("\n".join(lines[:130]), "utf-8")
