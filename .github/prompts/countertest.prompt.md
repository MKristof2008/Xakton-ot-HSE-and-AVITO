---
mode: ask
description: Сгенерировать контртест для конкретного решения через Qwen
---

# Промпт: контртест для решения

Скопируй в интерфейс Qwen. Замени `{...}` на свои значения.

```
Problem statement:
{вставь условие задачи}

Code under test:
{вставь код решения}

Known bug class to target: {класс ошибки из bug_library}

Give ONE input that triggers this bug and makes the code produce a wrong answer.
The input must satisfy every constraint of the problem.
Do not use the sample input from the statement.
Reply with the input only, no explanation, no code fences.
```

## После ответа

Сохрани ответ в `answer.txt` и запусти:

```
py ask_qwen.py --task {N} --sol {M} --check
```

Скрипт проверит вход и скажет: `WA`, `RE`, `TLE` или `AC`.

## Если ответил примером из условия

Добавь:

```
That is the sample from the statement. Give a different input.
```

## Если вход невалиден

```
That input violates the constraints. Fix only the violating values,
keep the structure. Output the input only.
```
