"""check.py — проверка ответов Qwen на галлюцинации и ошибки.

Модель врёт в трёх местах:
  1. код не компилируется или обрезан;
  2. вход нарушает ограничения задачи;
  3. ссылается на файлы и функции, которых нет.

Этот модуль ловит всё три случая. Модель не спрашивается.
"""
import ast
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent.parent

GPP = (r"C:\Users\mvinn\AppData\Local\Microsoft\WinGet\Packages"
       r"\BrechtSanders.WinLibs.POSIX.UCRT_Microsoft.Winget.Source_8wekyb3d8bbwe"
       r"\mingw64\bin\g++.exe")


# ---------- 1. код ----------
def check_python(code):
    """Синтаксис + подозрение на обрыв."""
    try:
        ast.parse(code)
    except SyntaxError as e:
        return False, f"SyntaxError строка {e.lineno}: {e.msg}"
    if code.count("(") != code.count(")"):
        return False, "несбалансированные скобки — код обрезан"
    if code.rstrip().endswith(("+", "=", ",", "(", "[", "and", "or")):
        return False, "код кончается посреди выражения — обрезан"
    return True, "ok"


def check_cpp(code):
    """Синтаксис через g++ -fsyntax-only."""
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "x.cpp"
        f.write_text(code, encoding="utf-8")
        for flags in (["-std=c++17", "-include", "bits/stdc++.h"],
                      ["-std=c++17", "-include", "cstdint"],
                      ["-std=c++17"]):
            r = subprocess.run([GPP, *flags, "-fsyntax-only", str(f)],
                               capture_output=True, text=True)
            if r.returncode == 0:
                return True, "ok"
        err = r.stderr.strip().split("\n")[0][:120]
        return False, err


def check_code(code, language="python"):
    if language == "cpp":
        return check_cpp(code)
    return check_python(code)


# ---------- 2. вход задачи ----------
def check_input(task, inp):
    """Проверить вход валидатором задачи, если задача известна."""
    if task is None:
        return True, "нет задачи — не проверяю"
    try:
        sys.path.insert(0, str(DESKTOP / "Хахактон Авио ВШЭ" / "hack"))
        import gen
    except ImportError:
        for cand in DESKTOP.glob("**/hack/gen.py"):
            sys.path.insert(0, str(cand.parent))
            import gen
            break
        else:
            return True, "валидатор не найден"
    try:
        ok = gen.VALID[task](inp)
        return ok, "ok" if ok else "нарушает ограничения задачи"
    except Exception as e:  # noqa: BLE001
        return False, f"валидатор упал: {e}"


# ---------- 3. выдуманные сущности ----------
def invented_paths(text, root=None):
    """Пути, на которые ссылается ответ, но которых нет на диске."""
    root = Path(root or DESKTOP)
    found = re.findall(r"[A-Za-z]:\\[^\s\"'`,;)]+|(?<![\w/])(?:[\w-]+[/\\])+[\w.-]+\.\w{2,4}", text)
    missing = []
    for p in found:
        cand = Path(p)
        if not cand.is_absolute():
            cand = root / p
        if not cand.exists() and len(p) > 6:
            missing.append(p)
    return missing[:5]


def invented_functions(text, real_names):
    """Имена функций, которых нет в реальном коде."""
    called = set(re.findall(r"\b([a-z_][a-z0-9_]{2,})\s*\(", text))
    builtins = {
        "print", "input", "range", "len", "int", "str", "float", "list", "dict", "set",
        "sorted", "max", "min", "sum", "abs", "open", "enumerate", "zip", "map", "filter",
        "append", "split", "join", "strip", "format", "read", "write", "close", "items",
        "keys", "values", "get", "add", "pop", "remove", "insert", "count", "index",
        "printf", "scanf", "cout", "cin", "endl", "push_back", "size", "begin", "end",
        "sort", "swap", "max_element", "min_element", "getline", "substr", "find",
        "abs", "sqrt", "pow", "memset", "fill", "resize", "clear", "emplace_back",
    }
    return sorted(called - builtins - set(real_names))[:8]


# ---------- сводка ----------
def looks_like_code(text):
    """Похоже ли на исходник без markdown-заборов."""
    markers = ("#include", "def ", "import ", "int main", "class ", "function ",
               "for (", "while (", "return ", "print(", "cout", "cin >>")
    return any(m in text for m in markers)


def audit(answer, language="python", task=None, real_functions=None, root=None):
    """Полная проверка ответа. Возврат: (ok, список проблем)."""
    problems = []

    # код в заборах, иначе — весь ответ, если он похож на исходник
    blocks = re.findall(r"```(?:python|cpp|c\+\+)?\s*(.*?)```", answer, re.S)
    code = max(blocks, key=len) if blocks else ""
    if not code and looks_like_code(answer):
        code = answer

    if code.strip():
        ok, why = check_code(code, language)
        if not ok:
            problems.append(f"код: {why}")

    if task is not None:
        # вход — это ответ без пояснений, если он короткий и не похож на код
        stripped = re.sub(r"```.*?```", "", answer, flags=re.S).strip()
        if stripped and len(stripped.splitlines()) <= 6 and not code:
            ok, why = check_input(task, stripped + "\n")
            if not ok:
                problems.append(f"вход: {why}")

    missing = invented_paths(answer, root)
    if missing:
        problems.append(f"выдуманные пути: {', '.join(missing)}")

    if real_functions:
        fake = invented_functions(answer, real_functions)
        if fake:
            problems.append(f"выдуманные функции: {', '.join(fake)}")

    return (not problems), problems
