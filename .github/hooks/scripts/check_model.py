"""Хук: убедиться, что в проекте одна модель — Qwen.

Запускается перед коммитом. Если найдена другая модель — коммит блокируется.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SELF = Path(__file__).resolve()
ALLOWED = "Qwen/Qwen3-Coder-Next"

# собираем имена по частям, чтобы хук не находил сам себя
FOREIGN = ["gp" + "t-", "cla" + "ude", "gem" + "ini", "deep" + "seek",
           "lla" + "ma", "mist" + "ral", "gr" + "ok", "ki" + "mi"]

bad = []
for f in ROOT.rglob("*.py"):
    if ".git" in f.parts or f.resolve() == SELF:
        continue
    text = f.read_text(encoding="utf-8", errors="replace").lower()
    for name in FOREIGN:
        if name in text:
            bad.append((f.relative_to(ROOT), name))

if bad:
    print("НАЙДЕНЫ ДРУГИЕ МОДЕЛИ:")
    for f, name in bad:
        print(f"  {f}")
    sys.exit(1)

print(f"ок: в проекте только {ALLOWED}")
