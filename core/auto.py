"""auto.py — полный автомат. Работает как я: перебор + модель, проверка кодом.

    py auto.py                      все задачи, все решения
    py auto.py --task 4             одна задача
    py auto.py --task 4 --sols 1,3  выбранные решения
    py auto.py --no-model           только локальный перебор, без квоты

Порядок на каждое решение:
  ФАЗА 1 — локальный перебор (бесплатно, без модели)
      граничные входы из ограничений, случайные малые, мутации
      обычно находит баг за секунды

  ФАЗА 2 — модель (только если перебор не справился)
      библиотека классов багов -> промпт -> вход -> проверка кодом

  ФАЗА 3 — проверка
      валидатор -> эталон работает -> жертва падает (WA/RE/TLE)

Результат: auto_out/<task>-<n>.in и auto_out/report.json
Ничего не отправляет на платформу.
"""
import argparse
import json
import os
import random
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent
OUT = HERE / "auto_out"
OUT.mkdir(exist_ok=True)

MODEL = "Qwen/Qwen3-Coder-Next"
BASE_URL = "https://hack-contest.hse-hack-club.ru/v1"


def find(glob):
    for p in DESKTOP.glob(glob):
        return p
    return None


HACK = find("**/hack/hackkit.py")
if not HACK:
    sys.exit("не нашёл hack/hackkit.py")
sys.path.insert(0, str(HACK.parent))
import gen        # noqa: E402
import hackkit    # noqa: E402

PROBLEMS = hackkit.SOL
BUGS = json.loads((HERE / "agent" / "agent.json").read_text(encoding="utf-8"))["bug_library"]

_qwen = None


def qwen():
    global _qwen
    if _qwen is None:
        from client import Qwen
        _qwen = Qwen()
    return _qwen


def ask(prompt, max_tokens=400, temperature=0.6):
    try:
        return qwen().ask(prompt, max_tokens=max_tokens, temperature=temperature)
    except Exception as e:  # noqa: BLE001
        if "Quota" in type(e).__name__ or "429" in str(e):
            raise SystemExit("квота исчерпана")
        print(f"      API: {str(e)[:80]}")
        return ""


# ---------------- ФАЗА 3: проверка ----------------
def verify(task, cand, ref, inp):
    """(verdict, detail). Жертва должна упасть."""
    if not gen.VALID[task](inp):
        return "INVALID", "нарушает ограничения"
    limit = hackkit.LIMITS[task]
    st, out, err, dt = hackkit.run(cand, inp, timeout=limit * 2)
    if st == "TLE":
        return "TLE", f"{dt:.2f}s > {limit}s"
    if st == "RE":
        return "RE", err.strip().split("\n")[0][:90]
    cst, cout, _, _ = hackkit.run(ref, inp, timeout=25)
    if cst != "OK":
        return "BAD_REF", cout[:50]
    chk = gen.CHECKER.get(task)
    if chk:
        ok, why = chk(inp, out)
        return ("OK" if ok else "WA"), why
    if hackkit.norm(out) != hackkit.norm(cout):
        return "WA", f"дало {out.strip()[:35]!r}, верно {cout.strip()[:35]!r}"
    return "AC", "верно"


# ---------------- ФАЗА 1: локальный перебор ----------------
def mutate(inp, task, rng):
    lines = inp.strip().split("\n")
    pos = [(li, ci) for li, line in enumerate(lines)
           for ci, tok in enumerate(line.split()) if tok.lstrip("-").isdigit()]
    if not pos:
        return None
    li, ci = rng.choice(pos)
    toks = lines[li].split()
    old = int(toks[ci])
    for new in rng.sample([1, 2, old + 1, max(1, old - 1), old * 2], 5):
        toks[ci] = str(new)
        lines[li] = " ".join(toks)
        out = "\n".join(lines) + "\n"
        if gen.VALID[task](out):
            return out
    return None


def smoke(task, cand, ref):
    """Быстрая проба: если решение медленное, перебор не имеет смысла."""
    rng = random.Random(task)
    for _ in range(3):
        inp = gen.SMALL[task](rng)
        if not gen.VALID[task](inp):
            continue
        st, _, _, dt = hackkit.run(cand, inp, timeout=5)
        if st in ("TLE", "RE"):
            return False, dt
        return True, dt
    return True, 0.0


def local_hunt(task, cand, ref, rounds=120, seed=0, budget=60.0):
    """Бесплатный перебор с жёстким лимитом времени."""
    rng = random.Random(seed + task)
    t0 = time.time()
    bases = []
    for i in range(rounds):
        if time.time() - t0 > budget:
            print(f"    бюджет {budget:.0f}s исчерпан на {i} входах", flush=True)
            break
        genf = gen.EDGE[task] if i % 3 == 0 else gen.SMALL[task]
        inp = genf(rng)
        if not gen.VALID[task](inp):
            continue
        bases.append(inp)
        verdict, detail = verify(task, cand, ref, inp)
        if verdict in ("WA", "RE", "TLE"):
            return inp, verdict, detail, "перебор"
        # мутации найденного валидного входа
        for _ in range(3):
            if time.time() - t0 > budget:
                break
            m = mutate(inp, task, rng)
            if not m:
                continue
            verdict, detail = verify(task, cand, ref, m)
            if verdict in ("WA", "RE", "TLE"):
                return m, verdict, detail, "мутация"

    if task in gen.BIG:
        for _ in range(2):
            inp = gen.BIG[task](rng)
            verdict, detail = verify(task, cand, ref, inp)
            if verdict in ("WA", "RE", "TLE"):
                return inp, verdict, detail, "предельный размер"
    return None


# ---------------- ФАЗА 2: модель ----------------
def clean_input(text):
    t = text.strip()
    m = re.search(r"```[a-z]*\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1)
    skip = ("Here", "Input:", "Output:", "This ", "Explanation", "The input",
            "ASSUMPTION", "BOUNDARY", "LINE:", "Note")
    lines = [ln for ln in t.splitlines() if not ln.strip().startswith(skip)]
    return "\n".join(lines).strip() + "\n"


def model_hunt(task, cand, ref, statement, code, per_bug=2):
    for bug in BUGS.get(str(task), []):
        for temp in (0.3, 0.9):
            for _ in range(per_bug):
                raw = ask(f"""Problem statement:
{statement[:2000]}

Code under test:
{code[:2000]}

Known bug class to target: {bug}

Give ONE input that triggers this bug and makes the code produce a wrong answer.
The input must satisfy every constraint of the problem.
Reply with the input only, no explanation, no code fences.""", temperature=temp)
                if not raw:
                    continue
                inp = clean_input(raw)
                verdict, detail = verify(task, cand, ref, inp)
                if verdict in ("WA", "RE", "TLE"):
                    return inp, verdict, detail, f"модель: {bug[:45]}"
                time.sleep(0.4)
    return None


# ---------------- конвейер ----------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", type=int)
    ap.add_argument("--sols")
    ap.add_argument("--no-model", action="store_true")
    ap.add_argument("--rounds", type=int, default=120)
    ap.add_argument("--budget", type=float, default=60.0,
                    help="секунд перебора на одно решение")
    ap.add_argument("--resume", action="store_true", help="пропускать уже найденные")
    a = ap.parse_args()

    tasks = [a.task] if a.task else list(range(1, 11))
    results = []
    total = 0

    for t in tasks:
        root = PROBLEMS / str(t)
        if not root.exists():
            continue
        files = sorted(root.iterdir())
        ref = next((f for f in files if "correct" in f.name.lower()), None)
        stmt = next((f for f in files if f.suffix == ".md"), None)
        cands = [f for f in files if f.suffix in (".py", ".cpp", ".cc")
                 and "correct" not in f.name.lower()]
        if not ref or not stmt:
            print(f"задача {t}: нет эталона или условия — пропуск")
            continue
        if a.sols:
            keep = {int(x) for x in a.sols.split(",")}
            cands = [c for c in cands if int(c.stem.split("-")[1]) in keep]

        statement = stmt.read_text(encoding="utf-8", errors="replace")
        print(f"\n=== задача {t} — {len(cands)} решений")

        for cand in cands:
            total += 1
            code = cand.read_text(encoding="utf-8", errors="replace")
            num = cand.stem.split("-")[1]
            dest = OUT / f"{t}-{num}.in"
            if a.resume and dest.exists():
                print(f"  {cand.name} — уже есть", flush=True)
                results.append({"task": t, "solution": f"{t}-{num}",
                                "verdict": "есть", "detail": "", "how": "ранее",
                                "file": dest.name})
                continue
            print(f"  {cand.name}", flush=True)

            t0 = time.time()
            fast, dt = smoke(t, cand, ref)
            if not fast:
                print(f"    решение медленное ({dt:.1f}s), перебор пропускаю", flush=True)
                hit = None
            else:
                hit = local_hunt(t, cand, ref, a.rounds, budget=a.budget)
            if hit:
                print(f"    перебор: {hit[1]} за {time.time()-t0:.1f}s", flush=True)
            elif not a.no_model:
                print(f"    перебор не справился, спрашиваю модель…", flush=True)
                hit = model_hunt(t, cand, ref, statement, code)
                if hit:
                    print(f"    модель: {hit[1]}", flush=True)
            if not hit:
                print(f"    не найдено", flush=True)
                continue

            inp, verdict, detail, how = hit
            dest.write_text(inp, encoding="utf-8")
            results.append({"task": t, "solution": f"{t}-{num}", "verdict": verdict,
                            "detail": detail, "how": how, "file": dest.name})
            print(f"    ✓ {dest.name}: {verdict} — {detail[:50]}", flush=True)

    (OUT / "report.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")

    print("\n" + "=" * 55)
    print(f"СЛОМАНО: {len(results)} из {total}")
    print(f"папка: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
