"""session.py — Qwen в отдельном окне, с инструкциями из файлов.

    py session.py                  интерактивная сессия
    py session.py "вопрос"         один запрос
    py session.py --files a.py "вопрос"

Инструкции подгружаются из qwen-lab/*.md и подклеиваются в каждый запрос:
  ALGORITHM.md       как искать баг и собирать контртест
  CODE-INSTRUCTION.md как получать целый код без обрыва

Команды в сессии:
  /exit      выход
  /reset     забыть историю
  /instr     показать, какие инструкции загружены
  /files x   добавить файл в контекст
  /help      справка

Сеть только к /v1/chat/completions. Ничего не отправляет на платформу.
"""
import argparse
import os
import re
import sys
from pathlib import Path

from client import Qwen, QuotaExhausted, BadKey

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent

BASE_URL = "https://hack-contest.hse-hack-club.ru/v1"
MODEL = "Qwen/Qwen3-Coder-Next"
INSTRUCTION_FILES = ["ALGORITHM.md", "CODE-INSTRUCTION.md"]
MAX_TOKENS = 3000


def find_token():
    p = os.getenv("HACK_TOKEN") or os.getenv("TEAM_API_KEY")
    if p:
        return p.strip()
    for cand in DESKTOP.glob("**/live/.secrets/participant.token"):
        return cand.read_text(encoding="utf-8").strip()
    sys.exit("нет ключа: положи в live/.secrets/participant.token")


_qwen = Qwen(key=find_token(), base_url=BASE_URL, model=MODEL)


def load_instructions():
    """Прочитать инструкции из файлов. Русский текст + английские промпты = проходит."""
    parts = []
    for name in INSTRUCTION_FILES:
        p = HERE / name
        if p.exists():
            body = p.read_text(encoding="utf-8")
            parts.append(f"=== {name} ===\n{body}")
    return "\n\n".join(parts)


def strip_fences(piece, first):
    p = piece
    if first:
        m = re.search(r"```[a-zA-Z0-9]*\s*\n", p)
        p = p[m.end():] if m else re.sub(r"^\s*```[a-zA-Z0-9]*\s*\n?", "", p)
    else:
        p = re.sub(r"^\s*```[a-zA-Z0-9]*\s*\n?", "", p)
    return re.sub(r"\n?```\s*$", "", p)


def ask(messages, max_tokens=MAX_TOKENS, temperature=0.3, show_stream=False):
    """Запрос с автопродолжением при обрыве по токенам."""
    text = ""
    for part in range(4):
        try:
            content, finish = _qwen.chat_full(
                messages, max_tokens=max_tokens, temperature=temperature)
        except QuotaExhausted:
            return text + "\n[квота исчерпана]"
        except BadKey:
            return text + "\n[ключ не принят]"
        except Exception as e:  # noqa: BLE001
            return text + f"\n[ошибка API: {e}]"

        piece = strip_fences(content, first=(part == 0))
        text += piece
        if show_stream and piece:
            print(piece, end="", flush=True)

        if finish != "length":
            break
        print(f"\n[обрезано на {len(text)}, продолжаю…]", file=sys.stderr)
        messages = messages + [
            {"role": "assistant", "content": text},
            {"role": "user", "content":
             "Your reply was cut off mid-line. Continue from the exact next character. "
             f"The last characters were:\n{text[-400:]}\n\n"
             "Rules: no code fences, no repetition, no explanation. "
             "Start exactly where the text stopped, even mid-line."},
        ]
    if show_stream:
        print()
    return text


MAX_FILE_BYTES = 20000


def read_files(paths):
    """Прочитать файлы. Если дали папку — взять все файлы внутри."""
    out = []
    for p in paths:
        f = Path(p)
        if not f.exists():
            print(f"[нет такого: {p}]", file=sys.stderr)
            continue

        if f.is_dir():
            inner = [x for x in sorted(f.iterdir()) if x.is_file()]
            if not inner:
                print(f"[папка пустая: {p}]", file=sys.stderr)
                continue
            print(f"[папка {f.name}: {len(inner)} файлов]", file=sys.stderr)
            for x in inner:
                out.append(_read_one(x))
            continue

        out.append(_read_one(f))
    return "\n\n".join(out)


def _read_one(f):
    try:
        body = f.read_text(encoding="utf-8", errors="replace")
    except (PermissionError, OSError) as e:
        return f"--- {f.name} ---\n[не удалось прочитать: {e}]"
    if len(body) > MAX_FILE_BYTES:
        body = body[:MAX_FILE_BYTES] + "\n… (обрезано)"
    return f"--- {f.name} ---\n{body}"


FIX_PROMPT = """Your previous answer was rejected by an automatic checker.

Problem: {problem}

Previous answer:
{answer}

Fix exactly that problem and reply again.
Rules: complete output, no placeholders, no invented file paths or function names.
"""


def checked_ask(messages, task=None, language="python", attempts=3,
                max_tokens=MAX_TOKENS, temperature=0.3, show_stream=False):
    """Запрос с проверкой ответа и автопереспросом при ошибке."""
    import check as chk

    answer = ask(messages, max_tokens=max_tokens, temperature=temperature,
                 show_stream=show_stream)
    for i in range(1, attempts):
        ok, problems = chk.audit(answer, language=language, task=task)
        if ok:
            if i > 1:
                print(f"[проверка пройдена с попытки {i}]", file=sys.stderr)
            return answer
        print(f"[проверка не прошла: {problems[0][:90]}]", file=sys.stderr)
        answer = ask(messages + [
            {"role": "assistant", "content": answer},
            {"role": "user", "content": FIX_PROMPT.format(
                problem="; ".join(problems), answer=answer[:3000])},
        ], max_tokens=max_tokens, temperature=temperature + 0.2)

    ok, problems = chk.audit(answer, language=language, task=task)
    if not ok:
        print(f"[ВНИМАНИЕ: ответ всё ещё с ошибками — {problems[0][:80]}]", file=sys.stderr)
    return answer


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("prompt", nargs="*")
    ap.add_argument("--files", action="append", default=[],
                    help="файл в контекст, можно несколько раз")
    ap.add_argument("--temp", type=float, default=0.3)
    ap.add_argument("--task", type=int, help="номер задачи для проверки входа")
    ap.add_argument("--lang", default="python", choices=["python", "cpp"])
    ap.add_argument("--no-instructions", action="store_true")
    a = ap.parse_args()

    instr = "" if a.no_instructions else load_instructions()
    extra = read_files(a.files) if a.files else ""

    def build(user_text, history):
        blocks = []
        if instr:
            blocks.append("Follow these instructions:\n\n" + instr)
        if extra:
            blocks.append("Files:\n\n" + extra)
        if history:
            blocks.append("Conversation so far:\n\n" + history)
        blocks.append("Request:\n" + user_text)
        return "\n\n".join(blocks)

    if a.prompt:
        # аргументы-команды (/files, /task ...) выполняем как в сессии
        first = " ".join(a.prompt).strip()
        # Git Bash превращает /task в C:/Program Files/Git/task — ловим и это
        looks_cmd = first.startswith("/") or "/Git/" in first or first.startswith("C:/Program")
        if looks_cmd:
            print("это команда сессии, а не вопрос.")
            print("открой интерактивную сессию:  qwen-session")
            print("или запусти без аргументов и введи команду там.")
            return 1
        print(checked_ask([{"role": "user", "content": build(first, "")}],
                          task=a.task, language=a.lang, temperature=a.temp))
        return 0

    print(f"Qwen ({MODEL})")
    print(f"инструкции: {len(instr)} символов из {', '.join(INSTRUCTION_FILES)}")
    print("команды: /exit  /reset  /instr  /files <путь>  /task N  /lang cpp  /check")
    print("каждый ответ проверяется на битый код и выдуманные пути")
    history = []
    task = None
    language = "python"
    last_answer = ""
    while True:
        try:
            line = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        if line in ("/exit", "/quit"):
            break
        if line == "/reset":
            history = []
            print("[история очищена]")
            continue
        if line == "/instr":
            print(instr[:1500] + ("…" if len(instr) > 1500 else ""))
            continue
        if line == "/help":
            print("/exit /reset /instr /files <путь> /task N /lang python|cpp /check")
            continue
        if line.startswith("/task "):
            try:
                task = int(line[6:].strip())
                print(f"[проверяю входы по ограничениям задачи {task}]")
            except ValueError:
                print("[нужен номер задачи, например /task 4]")
            continue
        if line.startswith("/lang "):
            language = "cpp" if "cpp" in line.lower() or "c++" in line else "python"
            print(f"[язык: {language}]")
            continue
        if line == "/check":
            import check as chk
            ok, problems = chk.audit(last_answer, language=language, task=task)
            print("[всё чисто]" if ok else "[проблемы: " + "; ".join(problems) + "]")
            continue
        if line.startswith("/files"):
            arg = line[6:].strip().strip('"')
            if not arg:
                print("как пользоваться:  /files <путь к файлу или папке>")
                print(r"пример:  /files C:\Users\mvinn\Desktop\задчи\problems_extracted\1")
                print("если путь с пробелами — оберни в кавычки")
                continue
            paths = [arg] if Path(arg).exists() else arg.split()
            added = read_files(paths)
            if added.strip():
                extra += "\n\n" + added
                print(f"[добавлено {len(added)} символов в контекст]")
            continue

        # любая другая команда с "/" — не отправляем в модель
        if line.startswith("/"):
            print(f"[неизвестная команда: {line.split()[0]}]")
            print("доступно: /files <путь>  /task N  /lang cpp  /check  /instr  /reset  /exit")
            continue

        hist_text = "\n\n".join(history[-6:])
        last_answer = checked_ask(
            [{"role": "user", "content": build(line, hist_text)}],
            task=task, language=language, temperature=a.temp, show_stream=True)
        history.append(f"User: {line}")
        history.append(f"Assistant: {last_answer[:1200]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
