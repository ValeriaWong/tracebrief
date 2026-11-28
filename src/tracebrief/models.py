"""Model clients (stack.md section 3).

Selection order: Groq (primary, gpt-oss-120b) if GROQ_API_KEY is set,
else Gemini (backup, 3.5-flash-lite) if GEMINI_API_KEY is set, else mock.
Keys come only from environment variables, never from files. Model IDs
are confirmed against the consoles at B1 (see AGENT.md); if an ID is
retired, change the default here and note it in AGENT.md.

429 rate limits: exponential backoff, max 3 retries, then raise
RateLimited and let the caller degrade to mock data + a note (stack.md
section 8). No retry loop ever runs unbounded.
"""

import json
import os
import time
import urllib.error
import urllib.request

GROQ_DEFAULT_MODEL = "openai/gpt-oss-120b"
GEMINI_DEFAULT_MODEL = "gemini-3.5-flash-lite"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_URL = ("https://generativelanguage.googleapis.com/v1beta/models"
              "/%s:generateContent")


class RateLimited(Exception):
    pass


class ModelClient:
    name = "mock"

    def complete(self, prompt, system=None):
        raise NotImplementedError


class MockClient(ModelClient):
    """Deterministic stand-in. Used when no key is set and in tests.
    Returns no model text: the B1 mock pipeline is deterministic and
    makes no model calls at all."""
    name = "mock"

    def complete(self, prompt, system=None):
        return {"text": "", "prompt_tokens": 0, "completion_tokens": 0}


def _post_json(url, payload, headers, timeout=120):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _with_backoff(fn):
    last = None
    for attempt in range(4):
        try:
            return fn()
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code == 429 and attempt < 3:
                time.sleep(2 ** attempt * 5)
                continue
            raise
    raise RateLimited("rate limited after retries: %s" % last)


class GroqClient(ModelClient):
    name = "groq"

    def __init__(self, api_key=None, model=None):
        self.api_key = api_key or os.environ.get("GROQ_API_KEY")
        if not self.api_key:
            raise ValueError("GROQ_API_KEY is not set")
        self.model = model or os.environ.get("TRACEBRIEF_GROQ_MODEL",
                                             GROQ_DEFAULT_MODEL)

    def complete(self, prompt, system=None):
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        payload = {"model": self.model, "messages": messages}
        headers = {"Authorization": "Bearer " + self.api_key,
                   "Content-Type": "application/json",
                   "User-Agent": "TraceBrief/0.1"}
        data = _with_backoff(lambda: _post_json(GROQ_URL, payload, headers))
        choice = data["choices"][0]["message"]["content"]
        usage = data.get("usage", {})
        return {"text": choice,
                "prompt_tokens": usage.get("prompt_tokens", 0),
                "completion_tokens": usage.get("completion_tokens", 0)}


class GeminiClient(ModelClient):
    name = "gemini"

    def __init__(self, api_key=None, model=None):
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY")
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY is not set")
        self.model = model or os.environ.get("TRACEBRIEF_GEMINI_MODEL",
                                             GEMINI_DEFAULT_MODEL)

    def complete(self, prompt, system=None):
        # The Gemini REST API takes the key as a query parameter; the key
        # is never written to any file or log by this client.
        url = GEMINI_URL % self.model + "?key=" + self.api_key
        parts = []
        if system:
            parts.append({"text": system + "\n\n" + prompt})
        else:
            parts.append({"text": prompt})
        payload = {"contents": [{"parts": parts}]}
        headers = {"Content-Type": "application/json",
                   "User-Agent": "TraceBrief/0.1"}
        data = _with_backoff(lambda: _post_json(url, payload, headers))
        candidates = data.get("candidates", [])
        text = ""
        if candidates:
            text = "".join(p.get("text", "")
                           for p in candidates[0].get("content", {})
                           .get("parts", []))
        usage = data.get("usageMetadata", {})
        return {"text": text,
                "prompt_tokens": usage.get("promptTokenCount", 0),
                "completion_tokens": usage.get("candidatesTokenCount", 0)}


def select_client():
    """Pick the first available client. Mock when no key is set."""
    if os.environ.get("GROQ_API_KEY"):
        try:
            return GroqClient()
        except ValueError:
            pass
    if os.environ.get("GEMINI_API_KEY"):
        try:
            return GeminiClient()
        except ValueError:
            pass
    return MockClient()
