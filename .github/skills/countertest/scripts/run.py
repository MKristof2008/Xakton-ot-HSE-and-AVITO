"""pipeline.py — прогон всех задач через Qwen и субагентов.

    py pipeline.py                  все 10 задач
    py pipeline.py --task 4         одна задача
    py pipeline.py --no-model       без запросов к модели (только проверка)

Порядок для каждой задачи:
  01-reader    инвентарь: условие, эталон, кандидаты
  03-solver    эталон (если в папке нет *-correct)
  04-reasoner  модель: какой баг в каждом кандидате
  Qwen         вход на каждую гипотезу
  06-verifier  проверка: валидатор, эталон, падение жертвы
  02-publisher ZIP + отчёт
  05-optimizer маршрутизация и кэш

Модель одна: Qwen/Qwen3-Coder-Next (client.py).
Ничего не отправляет на платформу.
"""
import argparse
import hashlib
import json
import re
import shutil
import statistics
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent
OUT = HERE / "pipeline_out"
CACHE = HERE / ".cache"
SPECS = HERE / "agents" / "specs"


def find(glob):
    for p in DESKTOP.glob(glob):
        return p
    return None


HACK = find("**/hack/hackkit.py")
if not HACK:
    sys.exit("не найден hack/hackkit.py")
sys.path.insert(0, str(HACK.parent))
sys.path.insert(0, str(HERE))
import gen        # noqa: E402
import hackkit    # noqa: E402

PROBLEMS = hackkit.SOL
BUGS = json.loads((HERE / "agent" / "agent.json").read_text(encoding="utf-8"))["bug_library"]


def spec(name):
    return json.loads((SPECS / f"{name}.json").read_text(encoding="utf-8"))


# ---------------- 05-optimizer: кэш и бюджет ----------------
class Budget:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self.calls = 0
        self.cached = 0
        self._qwen = None
        CACHE.mkdir(exist_ok=True)

    def ask(self, prompt, max_tokens=400, temperature=0.5):
        if not self.enabled:
            return ""
        h = hashlib.sha1(prompt.encode()).hexdigest()[:20]
        f = CACHE / f"{h}.txt"
        if f.exists():
            self.cached += 1
            return f.read_text(encoding="utf-8")
        if self._qwen is None:
            from client import Qwen
            self._qwen = Qwen()
        try:
            text = self._qwen.ask(prompt, max_tokens=max_tokens, temperature=temperature)
        except Exception as e:  # noqa: BLE001
            print(f"    модель: {str(e)[:70]}")
            return ""
        self.calls += 1
        if text:
            f.write_text(text, encoding="utf-8")
        return text


# ---------------- 01-reader ----------------
def read_inventory(root):
    s = spec("01-reader")
    lim = s["limits"]
    inv = []
    for p in sorted(root.iterdir())[: lim["max_files"]]:
        if not p.is_file():
            continue
        n = p.name.lower()
        if n.endswith(".md"):
            role = "statement"
        elif "correct" in n:
            role = "reference"
        elif p.suffix.lower() in (".py", ".cpp", ".cc", ".c"):
            role = "candidate"
        else:
            role = "other"
        inv.append({"path": p, "role": role})
    return inv


def read(path, limit=12000):
    return Path(path).read_text(encoding="utf-8", errors="replace")[:limit]


# ---------------- 06-verifier ----------------
def verify(task, cand, ref, inp):
    """Вердикт: жертва должна упасть."""
    if not gen.VALID[task](inp):
        return "INVALID", "нарушает ограничения"
    limit = hackkit.LIMITS[task]
    times = []
    for _ in range(3):
        st, out, err, dt = hackkit.run(cand, inp, timeout=limit * 2)
        if st == "RE":
            return "RE", err.strip().split("\n")[0][:70]
        times.append((st, out, dt))
        if st == "TLE":
            break
    if times[-1][0] == "TLE":
        return "TLE", f"дольше {limit}s"
    med = statistics.median(t for _, _, t in times)
    if med > limit:
        return "TLE", f"медиана {med:.2f}s > {limit}s"
    out = times[0][1]

    chk = gen.CHECKER.get(task)
    if chk:
        ok, why = chk(inp, out)
        return ("WA" if not ok else "AC"), why

    cst, cout, _, _ = hackkit.run(ref, inp, timeout=25)
    if cst != "OK":
        return "BAD_REF", cout[:40]
    if hackkit.norm(out) != hackkit.norm(cout):
        return "WA", f"дало {out.strip()[:30]!r}, верно {cout.strip()[:30]!r}"
    return "AC", "ответ верный"


def clean_input(text):
    t = text.strip()
    m = re.search(r"```[a-z]*\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1)
    skip = ("Here", "Input:", "Output:", "This ", "Explanation", "The input",
            "ASSUMPTION", "BOUNDARY", "LINE:", "Note", "```")
    lines = [ln for ln in t.splitlines() if not ln.strip().startswith(skip)]
    return "\n".join(lines).strip() + "\n"


# ---------------- 04-reasoner + Qwen ----------------
def model_hunt(task, cand, ref, statement, code, budget):
    """Перебрать классы багов: модель даёт вход, судья проверяет."""
    for bug in BUGS.get(str(task), []):
        for temp in (0.3, 0.9):
            raw = budget.ask(f"""Problem statement:
{statement[:1800]}

Code under test:
{code[:1800]}

Known bug class to target: {bug}

Give ONE input that triggers this bug and makes the code produce a wrong answer.
The input must satisfy every constraint of the problem.
Reply with the input only, no explanation, no code fences.""",
                             max_tokens=350, temperature=temp)
            if not raw:
                continue
            inp = clean_input(raw)
            verdict, detail = verify(task, cand, ref, inp)
            if verdict in ("WA", "RE", "TLE"):
                return inp, verdict, detail, bug
    return None


def local_hunt(task, cand, ref, budget_sec=30.0):
    """Быстрый перебор: границы и мелкий рандом."""
    import random
    rng = random.Random(task)
    t0 = time.time()
    for i in range(200):
        if time.time() - t0 > budget_sec:
            break
        g = gen.EDGE[task] if i % 3 == 0 else gen.SMALL[task]
        inp = g(rng)
        if not gen.VALID[task](inp):
            continue
        verdict, detail = verify(task, cand, ref, inp)
        if verdict in ("WA", "RE", "TLE"):
            return inp, verdict, detail, "перебор"
    return None


# ---------------- 02-publisher ----------------
def publish(files, scope):
    s = spec("02-publisher")
    OUT.mkdir(parents=True, exist_ok=True)
    files = [f for f in files if Path(f).exists()]
    if not files:
        return None
    dest = OUT / f"ct_{scope}.zip"
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, arcname=Path(f).name)
    return dest


# ---------------- конвейер ----------------
def run_task(task, budget, use_model=True, time_budget=30.0):
    root = PROBLEMS / str(task)
    if not root.exists():
        return {}
    inv = read_inventory(root)
    stmt = next((i["path"] for i in inv if i["role"] == "statement"), None)
    ref = next((i["path"] for i in inv if i["role"] == "reference"), None)
    cands = [i["path"] for i in inv if i["role"] == "candidate"]
    if not stmt or not ref:
        print(f"  задача {task}: нет условия или эталона")
        return {}

    statement = read(stmt)
    found = {}
    print(f"  кандидатов: {len(cands)}")

    for cand in cands:
        num = cand.stem.split("-")[1]
        existing = OUT / f"{task}-{num}.in"
        if existing.exists():
            found[num] = ("есть", "")
            continue
        # уже проверенный тест из final/ переносим, не тратя квоту
        ready = HERE / "final" / f"{task}-{num}.in"
        if ready.exists():
            shutil.copy(ready, existing)
            found[num] = ("есть", "")
            continue

        code = read(cand)
        hit = local_hunt(task, cand, ref, time_budget)
        how = "перебор"
        if not hit and use_model:
            hit = model_hunt(task, cand, ref, statement, code, budget)
            how = "Qwen"
        if not hit:
            print(f"    {cand.name}: не найдено")
            continue

        inp, verdict, detail, extra = hit
        existing.write_text(inp, encoding="utf-8")
        found[num] = (verdict, detail)
        print(f"    {cand.name}: {verdict} [{how}] {detail[:45]}")
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", type=int)
    ap.add_argument("--no-model", action="store_true")
    ap.add_argument("--budget", type=float, default=30.0, help="секунд перебора на решение")
    a = ap.parse_args()

    tasks = [a.task] if a.task else list(range(1, 11))
    OUT.mkdir(exist_ok=True)
    budget = Budget(enabled=not a.no_model)

    print(f"модель: {'выключена' if a.no_model else 'Qwen/Qwen3-Coder-Next'}")
    print(f"задачи: {PROBLEMS}\n")

    all_found = {}
    t0 = time.time()
    for t in tasks:
        print(f"задача {t}")
        all_found[t] = run_task(t, budget, not a.no_model, a.budget)

    # отчёт
    rows = [(f"{t}-{n}", v, d) for t, m in sorted(all_found.items())
            for n, (v, d) in sorted(m.items())]
    lines = ["# Результат конвейера", "", f"Найдено: **{len(rows)} из 50**", "",
             "| решение | вердикт | причина |", "|---|---|---|"]
    for n, v, d in rows:
        lines.append(f"| {n} | {v} | {d[:55]} |")
    (OUT / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    files = sorted(OUT.glob("*.in"))
    z = publish(files, "all")

    print(f"\n{'='*50}")
    print(f"найдено: {len(rows)} из 50 за {time.time()-t0:.0f}s")
    print(f"запросов к модели: {budget.calls}, из кэша: {budget.cached}")
    if z:
        print(f"архив: {z} — {len(files)} файлов")
    return 0


if __name__ == "__main__":
    sys.exit(main())
