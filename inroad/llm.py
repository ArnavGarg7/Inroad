"""Small client for any OpenAI-style API, with a backup provider and checked JSON output."""
import json
import os
import time
from dataclasses import dataclass

import httpx
from pydantic import BaseModel, ValidationError


class LLMError(Exception):
    pass


@dataclass
class Provider:
    name: str
    base_url: str
    model: str
    key: str


def providers_from_env() -> list[Provider]:
    found = []
    if key := os.getenv("GEMINI_API_KEY"):
        found.append(Provider("Gemini", "https://generativelanguage.googleapis.com/v1beta/openai",
                              os.getenv("GEMINI_MODEL") or "gemini-3.8-flash", key))
    if key := os.getenv("GROQ_API_KEY"):
        found.append(Provider("Groq", "https://api.groq.com/openai/v1",
                              os.getenv("GROQ_MODEL") or "openai/gpt-oss-120b", key))
    return found


def _call(p: Provider, messages: list[dict], client: httpx.Client, sleep, patient: bool) -> str:
    """Not patient: give up at once if the service is down, because another one is waiting."""
    body = {"model": p.model, "messages": messages, "response_format": {"type": "json_object"}, "reasoning_effort": "low"}
    for attempt in range(3):
        try:
            r = client.post(f"{p.base_url}/chat/completions", timeout=90 if patient else 45,
                            headers={"Authorization": f"Bearer {p.key}"},
                            json=body)
        except httpx.HTTPError as exc:
            if not patient or attempt == 2 or (attempt == 1 and isinstance(exc, httpx.TimeoutException)):
                raise LLMError(f"{p.name}: {type(exc).__name__}") from exc
            print(f"  {p.name} is slow or unreachable, trying again...")
            sleep(3)
            continue
        if r.status_code == 200:
            try:
                return r.json()["choices"][0]["message"]["content"] or ""
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise LLMError(f"{p.name}: unexpected reply") from exc
        if r.status_code == 400 and body.pop("reasoning_effort", None):
            continue  # this model has no such setting, so ask again without it
        if attempt < 2 and (r.status_code == 429 or patient and r.status_code in (500, 502, 503)):
            try:
                wait = float(r.headers.get("retry-after", ""))
            except ValueError:
                wait = 20 * (attempt + 1)
            print(f"  {p.name} is busy (HTTP {r.status_code}), trying again in {min(wait, 65):.0f}s...")
            sleep(min(wait, 65))
            continue
        raise LLMError(f"{p.name}: HTTP {r.status_code}")
    raise LLMError(f"{p.name}: no reply")


def ask(providers: list[Provider], system: str, user: str, schema: type[BaseModel],
        client: httpx.Client, sleep=time.sleep) -> tuple[BaseModel, Provider]:
    system += "\n\nReply with one JSON object matching this schema:\n" + json.dumps(schema.model_json_schema())
    errors = []
    # Quick try of each service, then a patient second round. A service that fails goes to the back of
    # the queue for the rest of the run, so one bad morning at Google does not slow down every step.
    order = [(p, False) for p in providers[:-1]] + [(p, True) for p in [*providers[-1:], *providers[:-1]]]
    for p, patient in order:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        for _ in range(2):
            try:
                text = _call(p, messages, client, sleep, patient)
            except LLMError as exc:
                errors.append(str(exc))
                if len(providers) > 1:
                    providers.remove(p)
                    providers.append(p)
                    print(f"  {exc}. Trying {providers[0].name}...")
                break
            try:
                return schema.model_validate_json(text[text.find("{"): text.rfind("}") + 1]), p
            except ValidationError as exc:
                errors.append(f"{p.name}: reply did not match the format")
                messages += [{"role": "assistant", "content": text[:4000]},
                             {"role": "user", "content": f"That did not match the schema: {str(exc)[:600]}\nReturn corrected JSON only."}]
    raise LLMError("; ".join(errors) or "no provider set")
