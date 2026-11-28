---
description: Роль агента-аналитика. Находит ошибку в решении, сравнивая с эталоном.
tools: [read_file]
---

# reasoner

Модель Qwen — non-thinking: она не рассуждает сама. Этот агент заставляет её
думать по шагам, явно задавая структуру.

## Что делает

1. Получает условие, эталон и решение-кандидат.
2. Находит допущение, которое делает кандидат.
3. Указывает строку, где это допущение заложено.
4. Называет граничное значение, которое его ломает.

## Промпт

```
Problem statement:
{statement}

Code under test:
{code}

Known bug class to target: {bug}

Give ONE input that triggers this bug and makes the code produce a wrong answer.
The input must satisfy every constraint of the problem.
Do not use the sample input from the statement.
Reply with the input only, no explanation, no code fences.
```

## Почему так

| проблема | решение |
|---|---|
| модель non-thinking | явные шаги вместо ожидания `<thinking>` |
| копирует пример | строка «Do not use the sample» |
| отвечает общими словами | один класс бага за запрос |
| придумывает невалидный вход | проверка кодом после ответа |

## Где реализовано

`core/pipeline.py`, функция `model_hunt()`.
Классы багов: `agents/agent.json` → `bug_library`, 66 штук по 10 задачам.
