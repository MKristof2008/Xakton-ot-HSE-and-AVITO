# Инструкция: как заставить Qwen отдавать целый код

Проблема: длинный ответ обрезается по `max_tokens`, и код приходит разорванным
посередине строки. Модель этого не замечает и не предупреждает.

## Что происходит на самом деле

Проверил на живых запросах:

| запрос | `max_tokens` | результат |
|---|---|---|
| короткая программа (5 строк) | 300 | целая |
| рюкзак с комментариями | 300 | **обрезано**, `finish_reason: length` |
| тот же | 1500 | целая, 1648 символов |
| тот же | 4000 | целая, 1244 символов |

Вывод: обрезка — не баг модели, а **лимит `max_tokens`**. Сервер честно возвращает
`finish_reason: length`, когда упёрся в него.

## Три способа получить целый код

### 1. Поднять `max_tokens` (простой)

```python
max_tokens = 3000
```

Хватает почти всегда. Цена — квота: даже если модель ответит короче,
резерв может списаться с запасом.

### 2. Продолжать с места обрыва (надёжный)

Если `finish_reason == "length"` — попросить продолжить:

```python
messages = [
    {"role": "user", "content": prompt},
    {"role": "assistant", "content": text_so_far},
    {"role": "user", "content":
     "Your reply was cut off mid-line. Continue from the exact next character. "
     f"The last characters were:\n{text_so_far[-400:]}\n\n"
     "Rules: no code fences, no repetition, no explanation. "
     "Start exactly where the text stopped, even mid-line."},
]
```

Ключевое в промпте:
- **показать хвост** — модель видит, где остановилась;
- **«no code fences»** — иначе она начнёт новый блок с ```python;
- **«even mid-line»** — иначе начнёт с новой строки и сломает отступ.

### 3. Убирать заборы при склейке (обязательно вместе с п.2)

Продолжение почти всегда начинается с ```` ```python ````. Если просто склеить —
получится ```` ```python ```` внутри кода, и файл не скомпилируется.

```python
def strip_fences(piece, first):
    p = piece
    if first:
        m = re.search(r"```[a-zA-Z0-9]*\s*\n", p)
        p = p[m.end():] if m else re.sub(r"^\s*```[a-zA-Z0-9]*\s*\n?", "", p)
    else:
        p = re.sub(r"^\s*```[a-zA-Z0-9]*\s*\n?", "", p)
    p = re.sub(r"\n?```\s*$", "", p)
    return p
```

## Как проверить, что код целый

Не глазами. Компилятором:

```python
import ast
ast.parse(code)          # Python
# C++: g++ -fsyntax-only file.cpp
```

Если `SyntaxError` — код битый, запрос надо повторить.
У меня было 4 попытки продолжения и 0 заборов — код валидный, 36 строк.

## Промпт, который снижает шанс обрезки

```
Write a complete solution. Output the code only, no explanation, no markdown.
Keep comments short. If the code does not fit, write it more compactly
rather than stopping in the middle.
```

Работает частично: модель всё равно любит длинные комментарии.

## Порядок действий

```
1. запрос с max_tokens 3000
2. finish_reason == "length"?  → продолжить с хвостом, до 4 раз
3. склеить, убрать заборы
4. ast.parse / g++ -fsyntax-only
5. битый код → повторить запрос один раз, потом сдаться
```

## Что не работает

| приём | почему |
|---|---|
| просто увеличить `max_tokens` до 8000 | квота кончится на 2-3 запросах |
| просить «покороче» | модель экономит на отступах, код ломается |
| склеивать без очистки заборов | `SyntaxError` на строке стыка |
| продолжать без показа хвоста | модель начинает заново |

## Где это уже встроено

`qwen-lab/agents/run.py`, класс `Model.ask()`:

- продолжает до 4 раз при `finish_reason == "length"`;
- чистит заборы на каждом куске;
- кэширует результат по хешу промпта.
