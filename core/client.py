"""client.py — минимальный клиент модели на стандартной библиотеке.

Без сторонних пакетов: только urllib. Модель одна — Qwen/Qwen3-Coder-Next,
адрес — официальный эндпоинт контеста.

    from client import Qwen
    q = Qwen()
    print(q.ask("hello"))
"""
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE_URL = "https://hack-contest.hse-hack-club.ru/v1"
MODEL_ID = "Qwen/Qwen3-Coder-Next"
DESKTOP = Path(__file__).resolve().parent.parent


def find_token():
    t = os.getenv("HACK_TOKEN") or os.getenv("TEAM_API_KEY")
    if t:
        return t.strip()
    for cand in DESKTOP.glob("**/live/.secrets/participant.token"):
        return cand.read_text(encoding="utf-8").strip()
    raise RuntimeError("нет ключа: положи в live/.secrets/participant.token")


class QuotaExhausted(RuntimeError):
    pass


class BadKey(RuntimeError):
    pass


class Qwen:
    def __init__(self, key=None, base_url=BASE_URL, model=MODEL_ID):
        self.key = key or find_token()
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.calls = 0

    def ask(self, prompt, max_tokens=800, temperature=0.3, timeout=300, retries=3):
        body = json.dumps({
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }).encode()
        last = ""
        for attempt in range(retries):
            req = urllib.request.Request(
                self.base_url + "/chat/completions", data=body,
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {self.key}"})
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    data = json.load(r)
                self.calls += 1
                return data["choices"][0]["message"].get("content") or ""
            except urllib.error.HTTPError as e:
                raw = e.read()[:400].decode("utf-8", "replace")
                if e.code == 429:
                    raise QuotaExhausted(raw)
                if e.code == 401:
                    raise BadKey(raw)
                last = f"HTTP {e.code}: {raw}"
                if e.code >= 500:
                    time.sleep(2 * (attempt + 1))
                    continue
                break
            except Exception as e:  # noqa: BLE001
                last = str(e)
                time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"модель недоступна: {last}")

    def chat(self, messages, max_tokens=800, temperature=0.3, timeout=300):
        body = json.dumps({
            "model": self.model, "messages": messages,
            "max_tokens": max_tokens, "temperature": temperature,
        }).encode()
        req = urllib.request.Request(
            self.base_url + "/chat/completions", data=body,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.key}"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            raw = e.read()[:400].decode("utf-8", "replace")
            if e.code == 429:
                raise QuotaExhausted(raw)
            raise RuntimeError(f"HTTP {e.code}: {raw}")
        self.calls += 1
        return data["choices"][0]["message"].get("content") or ""

    def chat_full(self, messages, max_tokens=800, temperature=0.3, timeout=300):
        """Как chat(), но возвращает (текст, finish_reason) для автопродолжения."""
        body = json.dumps({
            "model": self.model, "messages": messages,
            "max_tokens": max_tokens, "temperature": temperature,
        }).encode()
        req = urllib.request.Request(
            self.base_url + "/chat/completions", data=body,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.key}"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            raw = e.read()[:400].decode("utf-8", "replace")
            if e.code == 429:
                raise QuotaExhausted(raw)
            if e.code == 401:
                raise BadKey(raw)
            raise RuntimeError(f"HTTP {e.code}: {raw}")
        self.calls += 1
        ch = data["choices"][0]
        return ch["message"].get("content") or "", ch.get("finish_reason")


if __name__ == "__main__":
    q = Qwen()
    print(q.ask("Answer in one word: ok?", max_tokens=8))
