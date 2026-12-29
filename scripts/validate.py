#!/usr/bin/env python3
"""Check the data folder before anything uses it. Bad input is rejected with a reason, never fixed silently.

usage:
  python3 scripts/validate.py                 check every file and report (changes nothing)
  python3 scripts/validate.py 2026-12-29 ...  check those days
  python3 scripts/validate.py --stamp         check every day file and stamp the ones that pass
  python3 scripts/validate.py --staged        for the data folder's git pre-commit hook
  python3 scripts/validate.py --install-hook  add that hook (the dashboard does this itself when it starts)

A day file that passes gets `checked: <fingerprint>` as its last line. The fingerprint is a hash of the file's
contents, so any later edit (by hand, by another assistant, by a script) breaks it, and the dashboard refuses the
file until the check is run again. Only write_day() below writes day files, and it always checks first.

Exit status: 0 = all good, 1 = problems found (each printed with where, what was found, what was expected, the fix).
"""
import datetime as dt, hashlib, json, pathlib, re, subprocess, sys, yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import bkenv  # noqa: E402

ROOT = bkenv.DATA
STAMP = "checked"

STATUS = {"complete", "partial", "unlogged"}
DAY_TYPES = {"rest", "training", "big"}
KINDS = {"good", "bad", "info"}
EX_TYPES = {"gym", "run", "swim", "yoga", "ruck", "walk", "scooter", "hike", "ride", "other"}
SET_RX = re.compile(r"^(\d+(\.\d+)?x\d+|\d+(\.\d+)?kg@\d+(\.\d+)?m|\d+s|\d+(\.\d+)?kg@\d+s)$")
TIME_RX = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class Invalid(Exception):
    """A file failed the check. .problems holds one readable line per problem."""
    def __init__(self, path, problems):
        self.path, self.problems = path, problems
        super().__init__(f"{path}: " + "; ".join(problems))


def _p(where, found, expected, fix=None):
    s = f"{where}: found {found}, expected {expected}"
    return s + (f"\n      fix: {fix}" if fix else "")


def _short(v, n=60):
    s = repr(v)
    return s if len(s) <= n else s[:n] + "..."


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# ---------- the things a day file refers to ----------
def _y(p):
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else {}


def foods():
    starter = _y(bkenv.CODE / "foods" / "starter.yaml")
    mine = _y(ROOT / "foods.yaml") if (ROOT / "foods.yaml").resolve() != (bkenv.CODE / "foods" / "starter.yaml").resolve() else {}
    return {**starter, **mine}


def lifts():
    ex = _y(ROOT / "exercises.yaml")
    return set((ex.get("lifts") or {}).keys())


# ---------- fingerprint ----------
def _canon(o):
    if isinstance(o, dict): return {str(k): _canon(v) for k, v in o.items()}
    if isinstance(o, list): return [_canon(v) for v in o]
    if isinstance(o, (dt.date, dt.datetime)): return o.isoformat()
    return o


def fingerprint(d):
    body = {k: v for k, v in d.items() if k != STAMP}
    return hashlib.sha256(json.dumps(_canon(body), sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def stamped_ok(d):
    """True when the file carries a fingerprint that matches its contents (it passed the check and wasn't edited since)."""
    return isinstance(d, dict) and d.get(STAMP) == fingerprint(d)


# ---------- day files ----------
def _coach(where, v, out):
    if not isinstance(v, list):
        out.append(_p(where, f"a {type(v).__name__} ({_short(v, 40)})", "a list of {kind, text}",
                      "coach:\n        - {kind: good, text: '...'}   # kind: good | bad | info"))
        return
    for i, c in enumerate(v, 1):
        w = f"{where} item {i}"
        if not isinstance(c, dict):
            out.append(_p(w, _short(c, 40), "{kind, text}", "- {kind: info, text: '...'}")); continue
        if c.get("kind") not in KINDS:
            out.append(_p(w + " kind", _short(c.get("kind")), "good, bad or info"))
        if not isinstance(c.get("text"), str) or not c.get("text").strip():
            out.append(_p(w + " text", _short(c.get("text")), "some text"))


def _time(where, v, out):
    if v is None: return
    if isinstance(v, int):   # YAML reads 9:46 (no leading zero, unquoted) as the number 586
        h, m = divmod(v, 60)
        out.append(_p(where, f"the number {v}", "a time like '09:46'", f"time: '{h:02d}:{m:02d}'  (quote it, with a leading zero)"))
    elif not (isinstance(v, str) and TIME_RX.match(v)):
        out.append(_p(where, _short(v), "a time like '09:46'"))


def check_day(d, path=None, F=None, L=None):
    """Problems with one day file, as readable lines. Empty list = the file passes."""
    out = []
    if not isinstance(d, dict):
        return [_p("the file", type(d).__name__, "a YAML mapping (date:, status:, meals: ...)")]
    F = foods() if F is None else F
    L = lifts() if L is None else L
    date = d.get("date")
    if not isinstance(date, (dt.date, str)) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(date)):
        out.append(_p("date", _short(date), "a date like 2026-12-29"))
    elif path is not None and pathlib.Path(path).stem != str(date):
        out.append(_p("date", str(date), f"{pathlib.Path(path).stem} (the file's name)"))
    if d.get("status") not in STATUS:
        out.append(_p("status", _short(d.get("status")), "complete, partial or unlogged"))
    for k in ("day_type", "day_type_override"):
        if k in d and d[k] not in DAY_TYPES:
            out.append(_p(k, _short(d[k]), "rest, training or big"))
    for k in ("note", "notepad_label"):
        if k in d and d[k] is not None and not isinstance(d[k], str):
            out.append(_p(k, _short(d[k]), "text"))
    if "steps" in d and d["steps"] is not None and not (isinstance(d["steps"], int) and not isinstance(d["steps"], bool) and d["steps"] >= 0):
        out.append(_p("steps", _short(d["steps"]), "a whole number"))

    w = d.get("weight")
    if w is not None:
        if not isinstance(w, dict) or not _num(w.get("kg")) or not 20 <= w["kg"] <= 300:
            out.append(_p("weight", _short(w), "{kg: 75.3, fasted: true, time: '08:20', ...}"))
        else:
            if "fasted" in w and not isinstance(w["fasted"], bool):
                out.append(_p("weight fasted", _short(w["fasted"]), "true or false"))
            _time("weight time", w.get("time"), out)
            for k, v in w.items():
                if k in ("kg", "fasted", "time", "source", "note", "device") or v is None: continue
                if not _num(v): out.append(_p(f"weight {k}", _short(v), "a number"))

    if "coach" in d: _coach("coach", d["coach"], out)

    feel = d.get("feel")
    if feel is not None:
        if not isinstance(feel, dict): out.append(_p("feel", _short(feel), "{overall: 4, mood: 4, ...}"))
        else:
            for k, v in feel.items():
                if k == "note": continue
                if not (_num(v) and 1 <= v <= 5): out.append(_p(f"feel {k}", _short(v), "a score from 1 to 5"))

    for i, s in enumerate(d.get("symptoms") or [], 1):
        if not isinstance(s, dict) or not isinstance(s.get("what"), str):
            out.append(_p(f"symptoms item {i}", _short(s), "{what: headache, severity: 1}")); continue
        if "severity" in s and s["severity"] not in (1, 2, 3):
            out.append(_p(f"symptoms item {i} severity", _short(s["severity"]), "1, 2 or 3"))
        _time(f"symptoms item {i} time", s.get("time"), out)
    if "symptoms" in d and d["symptoms"] is not None and not isinstance(d["symptoms"], list):
        out.append(_p("symptoms", _short(d["symptoms"]), "a list"))

    bp = ((d.get("vitals") or {}) if isinstance(d.get("vitals"), dict) else {}).get("bp")
    for i, r in enumerate(bp or [], 1):
        if not isinstance(r, dict) or not _num(r.get("sys")) or not _num(r.get("dia")):
            out.append(_p(f"vitals bp reading {i}", _short(r), "{time: '07:10', sys: 118, dia: 76, pulse: 52}")); continue
        _time(f"vitals bp reading {i} time", r.get("time"), out)

    ex = d.get("exercise")
    if ex is not None and not isinstance(ex, list):
        out.append(_p("exercise", _short(ex), "a list of sessions"))
    for i, e in enumerate(ex or [], 1):
        where = f"exercise {i}"
        if not isinstance(e, dict):
            out.append(_p(where, _short(e), "a session ({type: gym, ...})")); continue
        where += f" ({e.get('type')})"
        if e.get("type") not in EX_TYPES:
            out.append(_p(where + " type", _short(e.get("type")), ", ".join(sorted(EX_TYPES))))
        _time(where + " start", e.get("start"), out)
        if "coach" in e: _coach(where + " coach", e["coach"], out)
        if "note" in e and e["note"] is not None and not isinstance(e["note"], str):
            out.append(_p(where + " note", _short(e["note"]), "text"))
        for k in ("duration_min", "distance_km", "distance_m"):
            if k in e and e[k] is not None and not _num(e[k]):
                out.append(_p(f"{where} {k}", _short(e[k]), "a number"))
        if "lifts" in e and not isinstance(e["lifts"], list):
            out.append(_p(where + " lifts", _short(e["lifts"]), "a list of {ex, sets}"))
        for j, lf in enumerate(e.get("lifts") or [], 1):
            lw = f"{where} lift {j}"
            if not isinstance(lf, dict):
                out.append(_p(lw, _short(lf), "{ex: smith-squat, sets: [60x10, 80x10]}")); continue
            lw += f" ({lf.get('ex')})"
            if L and lf.get("ex") not in L:
                out.append(_p(lw, f"the lift {_short(lf.get('ex'))}", "a lift listed in exercises.yaml",
                              "use its exercises.yaml name, or add the lift to exercises.yaml first"))
            sets = lf.get("sets")
            if not isinstance(sets, list) or not sets:
                out.append(_p(lw + " sets", _short(sets), "a list like [60x10, 80x10]"))
            else:
                for s in sets:
                    if not (isinstance(s, str) and SET_RX.match(s)):
                        hint = " (bodyweight sets need quotes: '0x8')" if isinstance(s, int) else ""
                        out.append(_p(lw + " set", _short(s), "<kg>x<reps>, <kg>kg@<m>m or <sec>s" + hint))
            if "note" in lf and lf["note"] is not None and not isinstance(lf["note"], str):
                out.append(_p(lw + " note", _short(lf["note"]), "text"))
        for j, c in enumerate(e.get("circuits") or [], 1):
            if not isinstance(c, list) or (L and any(x not in L for x in c)):
                out.append(_p(f"{where} circuit {j}", _short(c), "a list of exercises.yaml lift names"))

    meals = d.get("meals")
    if meals is not None and not isinstance(meals, dict):
        out.append(_p("meals", _short(meals), "breakfast:, lunch:, dinner:, snacks:"))
    for meal, items in (meals or {}).items() if isinstance(meals, dict) else []:
        if items is None: continue
        if not isinstance(items, list):
            out.append(_p(f"meals {meal}", _short(items), "a list of items (or [])")); continue
        for j, it in enumerate(items, 1):
            iw = f"{meal} item {j}"
            if not isinstance(it, dict) or not isinstance(it.get("raw"), str) or not it["raw"].strip():
                out.append(_p(iw, _short(it), "{raw: '60g oats', time: '08:30'}")); continue
            iw += f" ({it['raw'][:30]})"
            _time(iw + " time", it.get("time"), out)
            for c in it.get("parsed") or []:
                if not isinstance(c, dict) or c.get("item") not in F:
                    out.append(_p(iw + " parsed", _short(c), "a food in foods.yaml", "run compute.py; don't edit parsed by hand"))
    return out


# ---------- the shared files ----------
def check_foods(F=None):
    out = []
    F = foods() if F is None else F
    owner = {}
    for key, f in F.items():
        w = f"foods {key}"
        if not isinstance(f, dict):
            out.append(_p(w, _short(f), "{aliases: [...], per100: {...}}")); continue
        if not ("per100" in f or "unit" in f or f.get("era")):
            out.append(_p(w, "no per100 or unit", "macros per 100 g (per100:) or per unit (unit:)"))
        for blk in ("per100", "unit"):
            for k, v in (f.get(blk) or {}).items():
                if not _num(v) or v < 0: out.append(_p(f"{w} {blk} {k}", _short(v), "a number, 0 or more"))
        for k in ("unit_g", "default_g", "cup_ml"):
            if k in f and not (_num(f[k]) and f[k] > 0): out.append(_p(f"{w} {k}", _short(f[k]), "a number above 0"))
        al = f.get("aliases") or []
        if not isinstance(al, list) or not all(isinstance(a, str) for a in al):
            out.append(_p(f"{w} aliases", _short(al), "a list of names")); continue
        for a in al:
            o = owner.setdefault(a.lower().strip(), key)
            if o != key:
                out.append(_p(f"foods alias '{a}'", f"claimed by both {o} and {key}", "one food per name",
                              f"remove '{a}' from one of them (logs naming it go to whichever matches first)"))
    return out


def check_settings(F=None):
    out = []
    F = foods() if F is None else F
    s = _y(ROOT / "settings.yaml")
    for key, rules in (s.get("eras") or {}).items():
        for r in rules or []:
            if not isinstance(r, dict) or r.get("use") not in F:
                out.append(_p(f"settings eras {key}", _short(r), "{from: date, use: <a food in foods.yaml>}"))
    return out


def check_targets():
    out = []
    t = _y(ROOT / "targets.yaml")
    for i, b in enumerate(t.get("intake") or [], 1):
        w = f"targets intake block {i} ({b.get('label') if isinstance(b, dict) else '?'})"
        if not isinstance(b, dict) or not b.get("from"):
            out.append(_p(w, _short(b), "{from: date, kcal: {...}, protein_g: {min: ...}}")); continue
        for k, v in (b.get("kcal") or {}).items():
            if not (isinstance(v, list) and len(v) == 2 and all(_num(x) for x in v) and v[0] <= v[1]):
                out.append(_p(f"{w} kcal {k}", _short(v), "[low, high]"))
        for k in ("fat_g", "carbs_g"):
            v = b.get(k)
            if v is not None and not (isinstance(v, list) and len(v) == 2 and all(_num(x) for x in v) and v[0] <= v[1]):
                out.append(_p(f"{w} {k}", _short(v), "[low, high]"))
    return out


def check_shared():
    F = foods()
    return check_foods(F) + check_settings(F) + check_targets()


# ---------- the only way a day file gets written ----------
def write_day(path, d, F=None, L=None):
    """Check a day, stamp it and write it. Raises Invalid (and writes nothing) if it fails."""
    path = pathlib.Path(path)
    d = {k: v for k, v in d.items() if k != STAMP}
    problems = check_day(d, path, F, L)
    if problems:
        raise Invalid(path, problems)
    d[STAMP] = fingerprint(d)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(d, sort_keys=False, allow_unicode=True, default_flow_style=None, width=200), encoding="utf-8")
    return d


def report(path, problems, out=sys.stdout):
    rel = path.relative_to(ROOT) if str(path).startswith(str(ROOT)) else path
    print(f"\n{rel}: rejected, {len(problems)} problem{'s' * (len(problems) != 1)}", file=out)
    for p in problems:
        print("  - " + p, file=out)


HOOK_MARK = "# body-kaizen data check"
WORKFLOW = """# body-kaizen data check: runs scripts/validate.py on every push, so a commit that skipped the local
# pre-commit hook (git commit --no-verify) is still caught. Uses the public Body Kaizen code; your data stays private.
name: Data check
on: [push, pull_request]
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7.0.1
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7.0.1
        with:
          repository: craigbennett1981/body-kaizen
          path: .body-kaizen-code
      - run: pip install "pyyaml>=6.0.3,<7"
      - run: FT_DATA="$GITHUB_WORKSPACE" python3 .body-kaizen-code/scripts/validate.py
"""


def install_hook(data=None, python=None):
    """Make the data folder's git refuse commits that fail the check. Returns what was done, or None.
    Leaves a pre-commit hook it didn't write alone. Adds the GitHub check only when the folder pushes to GitHub."""
    data = pathlib.Path(data or ROOT)
    git_dir = data / ".git"
    if not git_dir.is_dir(): return None
    done = []
    hook = git_dir / "hooks" / "pre-commit"
    body = (f"#!/bin/sh\n{HOOK_MARK} (scripts/validate.py): a day file that fails the check, or changed since it was\n"
            f"# checked, can't be committed. The message says what to fix.\n"
            f'FT_DATA="$(git rev-parse --show-toplevel)" exec "{python or sys.executable}" "{pathlib.Path(__file__).resolve()}" --staged\n')
    if not hook.exists() or HOOK_MARK in hook.read_text(encoding="utf-8", errors="replace"):
        if not hook.exists() or hook.read_text(encoding="utf-8") != body:
            hook.parent.mkdir(exist_ok=True); hook.write_text(body, encoding="utf-8"); hook.chmod(0o755); done.append("pre-commit hook")
    git = bkenv.git_exe()
    remote = subprocess.run([git, "remote", "-v"], cwd=data, capture_output=True, text=True).stdout if git else ""
    wf = data / ".github" / "workflows" / "validate.yml"
    # a remote whose host is github.com: git@github.com:owner/repo, https://github.com/owner/repo, ssh://git@github.com/...
    on_github = any(re.match(r"^(?:[a-z+]+://)?(?:[^@/\s]+@)?github\.com[:/]", url, re.I)
                    for url in (line.split()[1] for line in remote.splitlines() if len(line.split()) > 1))
    if on_github and not wf.exists():
        wf.parent.mkdir(parents=True, exist_ok=True); wf.write_text(WORKFLOW, encoding="utf-8"); done.append("GitHub check")
    return done or None


def _staged():
    git = bkenv.git_exe() or "git"
    r = subprocess.run([git, "diff", "--cached", "--name-only", "--diff-filter=ACM"], cwd=ROOT, capture_output=True, text=True)
    return [ROOT / f for f in r.stdout.split()]


def main(argv):
    stamp = "--stamp" in argv
    staged = "--staged" in argv
    want = [a for a in argv if not a.startswith("--")]
    if "--install-hook" in argv:
        done = install_hook()
        print("installed: " + ", ".join(done) if done else "nothing to install (no git history, or already installed)")
        return 0
    bad = 0
    staged_files = _staged() if staged else []
    shared_names = {"foods.yaml", "settings.yaml", "targets.yaml", "overrides.yaml", "exercises.yaml"}
    # on commit, the shared files are checked only when they are part of it, so a sync isn't blocked by them
    shared = check_shared() if not staged or any(p.name in shared_names and p.parent == ROOT for p in staged_files) else []
    if shared:
        report(pathlib.Path("foods.yaml / settings.yaml / targets.yaml"), shared)
    F, L = foods(), lifts()
    if staged:
        files = [p for p in staged_files if p.suffix == ".yaml" and p.parent.parent.name == "days" and p.exists()]
    else:
        files = sorted((ROOT / "days").rglob("*.yaml"))
        if want: files = [f for f in files if f.stem in set(want)]
    stamped = 0
    for f in files:
        try:
            d = yaml.safe_load(f.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            bad += 1; report(f, [f"the file isn't valid YAML: {str(e).splitlines()[0]}"]); continue
        problems = check_day(d, f, F, L)
        if problems:
            bad += 1; report(f, problems); continue
        if staged and not stamped_ok(d):
            bad += 1; report(f, ["it changed since it was last checked (no matching `checked:` line)\n"
                                 "      fix: run scripts/compute.py <date>, which checks and stamps it"]); continue
        if stamp and not stamped_ok(d):
            write_day(f, d, F, L); stamped += 1
    n = len(files)
    print(f"\n{n - bad} of {n} day file{'s' * (n != 1)} pass" + (f", {stamped} stamped" if stamp else "")
          + ("" if not shared else f"; {len(shared)} problem{'s' * (len(shared) != 1)} in the shared files (above)"))
    return 1 if bad or shared else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
