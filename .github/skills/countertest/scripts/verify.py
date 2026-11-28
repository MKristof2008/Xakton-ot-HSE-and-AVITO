"""verify.py — проверка контртеста. Часть навыка countertest."""
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "core"))
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "hack"))
import gen
import hackkit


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


