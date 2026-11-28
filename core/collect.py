"""collect.py — собрать все найденные контртесты в одну папку и проверить.

Источники:
  Хахактон Авио ВШЭ/hack/found/*.in    — 50 проверенных тестов
  qwen-lab/auto_out/*.in               — найденные автоматом
  qwen-lab/agent/out/ok/*.in           — найденные агентом
  qwen-lab/team/out                    — вердикты

Для каждого файла:
  - валидатор ограничений
  - эталон работает
  - жертва падает (WA / RE / TLE, TLE по медиане из 3)

Результат: final/<task>-<n>.in только рабочие + final/report.md
Ничего не отправляет.
"""
import json
import shutil
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent
FINAL = HERE / "final"
FINAL.mkdir(exist_ok=True)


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


def sources():
    """Все места, где лежат .in файлы."""
    out = []
    for pat in ("**/hack/found/*.in", "**/qwen-lab/auto_out/*.in",
                "**/qwen-lab/agent/out/ok/*.in", "**/qwen-lab/agent_found/*.in"):
        out.extend(DESKTOP.glob(pat))
    return sorted(set(out))


def parse_name(p):
    """1-1.in -> (1, 1). Нужен номер задачи и номер решения."""
    stem = p.stem
    if "-" not in stem:
        return None
    a, b = stem.split("-", 1)
    if not a.isdigit() or not b.split("_")[0].isdigit():
        return None
    return int(a), int(b.split("_")[0])


def check(task, num, inp):
    """Вернуть вердикт для решения task-num на этом входе."""
    if not gen.VALID[task](inp):
        return "INVALID", "нарушает ограничения"
    cand = hackkit.src_path(task, f"{task}-{num}")
    ref = hackkit.src_path(task, f"{task}-correct")
    limit = hackkit.LIMITS[task]

    times = []
    for _ in range(3):
        st, out, err, dt = hackkit.run(cand, inp, timeout=limit * 2)
        if st == "RE":
            return "RE", err.strip().split("\n")[0][:80]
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
        return "BAD_REF", cout[:50]
    if hackkit.norm(out) != hackkit.norm(cout):
        return "WA", f"дало {out.strip()[:30]!r}, верно {cout.strip()[:30]!r}"
    return "AC", "ответ верный"


def main():
    best = {}   # (task, num) -> (verdict, detail, path)
    for p in sources():
        key = parse_name(p)
        if not key:
            continue
        task, num = key
        if (task, num) in best:
            continue
        inp = p.read_text(encoding="utf-8", errors="replace")
        verdict, detail = check(task, num, inp)
        print(f"{p.name:14} {verdict:8} {detail[:60]}", flush=True)
        if verdict in ("WA", "RE", "TLE"):
            best[(task, num)] = (verdict, detail, p)

    # копируем только рабочие
    for old in FINAL.glob("*.in"):
        old.unlink()
    rows = []
    for (task, num), (verdict, detail, p) in sorted(best.items()):
        dest = FINAL / f"{task}-{num}.in"
        shutil.copy(p, dest)
        rows.append((f"{task}-{num}", verdict, detail))

    lines = ["# Итоговые контртесты", "", f"Рабочих: **{len(rows)} из 50**", "",
             "| решение | вердикт | почему |", "|---|---|---|"]
    for name, verdict, detail in rows:
        lines.append(f"| {name} | {verdict} | {detail[:60]} |")
    (FINAL / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (FINAL / "report.json").write_text(
        json.dumps([{"solution": n, "verdict": v, "detail": d} for n, v, d in rows],
                   ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\nИТОГО: {len(rows)} из 50")
    print(f"папка: {FINAL}")
    missing = [f"{t}-{n}" for t in range(1, 11) for n in range(1, 6)
               if (t, n) not in best]
    if missing:
        print(f"нет тестов для: {', '.join(missing)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
