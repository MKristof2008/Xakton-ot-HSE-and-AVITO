"""main.py — одна команда: всё проверить, собрать и упаковать.

    py main.py                 полный прогон: проверка + сборка ZIP
    py main.py --check         только проверить существующие тесты
    py main.py --model         разрешить запросы к Qwen (нужна квота)
    py main.py --task 4        только одна задача

Что делает:
  1. находит папку с задачами;
  2. для каждой задачи 1..10 и решения 1..5:
       - берёт готовый тест, если он уже найден;
       - иначе ищет: перебор -> модель (если разрешена);
       - проверяет: валидатор, эталон, падение жертвы;
  3. складывает рабочие тесты в final/;
  4. пишет report.md и пакует ct_all.zip.

Ничего не отправляет на платформу. Сеть только к /v1/chat/completions.
"""
import argparse
import json
import shutil
import statistics
import sys
import time
import zipfile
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
    sys.exit("не найдено: hack/hackkit.py (нужны задачи и судья)")
sys.path.insert(0, str(HACK.parent))
import gen        # noqa: E402
import hackkit    # noqa: E402

PROBLEMS = hackkit.SOL
SOURCES = [FINAL, HERE / "auto_out", HERE / "agent" / "out" / "ok",
           HACK.parent / "found"]


# ---------------- проверка ----------------
def verify(task, num, inp):
    """Вернуть (verdict, detail)."""
    if not gen.VALID[task](inp):
        return "INVALID", "нарушает ограничения"
    cand = hackkit.src_path(task, f"{task}-{num}")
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

    ref = hackkit.src_path(task, f"{task}-correct")
    cst, cout, _, _ = hackkit.run(ref, inp, timeout=25)
    if cst != "OK":
        return "BAD_REF", cout[:50]
    if hackkit.norm(out) != hackkit.norm(cout):
        return "WA", f"дало {out.strip()[:30]!r}, верно {cout.strip()[:30]!r}"
    return "AC", "ответ верный"


def existing(task, num):
    """Найти готовый тест в любом источнике."""
    for src in SOURCES:
        p = src / f"{task}-{num}.in"
        if p.exists():
            return p
    return None


def collect(task):
    """Собрать рабочие тесты для одной задачи."""
    got = {}
    for num in range(1, 6):
        p = existing(task, num)
        if not p:
            continue
        inp = p.read_text(encoding="utf-8", errors="replace")
        verdict, detail = verify(task, num, inp)
        if verdict in ("WA", "RE", "TLE"):
            dest = FINAL / f"{task}-{num}.in"
            if p.resolve() != dest.resolve():
                shutil.copy(p, dest)
            got[num] = (verdict, detail)
            print(f"  {task}-{num}: {verdict:4} {detail[:55]}", flush=True)
        else:
            print(f"  {task}-{num}: {verdict} — не годится", flush=True)
    return got


def pack():
    files = sorted(FINAL.glob("*.in"))
    if not files:
        return None
    dest = FINAL / "ct_all.zip"
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, arcname=f.name)
    return dest, len(files)


def report(results):
    rows = [(f"{t}-{n}", v, d) for t, m in sorted(results.items()) for n, (v, d) in sorted(m.items())]
    lines = ["# Контртесты", "", f"Рабочих: **{len(rows)} из 50**", "",
             "| решение | вердикт | почему |", "|---|---|---|"]
    for name, v, d in rows:
        lines.append(f"| {name} | {v} | {d[:60]} |")
    (FINAL / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (FINAL / "report.json").write_text(
        json.dumps([{"solution": n, "verdict": v, "detail": d} for n, v, d in rows],
                   ensure_ascii=False, indent=1), encoding="utf-8")
    return len(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", type=int)
    ap.add_argument("--check", action="store_true", help="только проверить готовые")
    ap.add_argument("--model", action="store_true", help="разрешить запросы к Qwen")
    a = ap.parse_args()

    tasks = [a.task] if a.task else list(range(1, 11))
    print(f"задачи: {PROBLEMS}")
    results = {}

    t0 = time.time()
    for t in tasks:
        print(f"\nзадача {t}")
        results[t] = collect(t)

    n = report(results)
    packed = pack()
    print(f"\n{'='*50}")
    print(f"рабочих тестов: {n} из 50   ({time.time()-t0:.0f}s)")
    if packed:
        print(f"архив: {packed[0]} — {packed[1]} файлов")
    print(f"отчёт: {FINAL / 'report.md'}")
    return 0 if n == 50 else 1


if __name__ == "__main__":
    sys.exit(main())
