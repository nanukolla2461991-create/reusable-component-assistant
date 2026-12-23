import json
from types import SimpleNamespace

import httpx2 as httpx  # google-genai is built on httpx2
import pytest
from google import genai
from google.genai import errors, types

from app import ai, ai_gemini
from app.models import TicketAnalysis
from test_ai import ANALYSIS, TICKET


class FakeModels:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    async def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


def use_fake_gemini(monkeypatch, response=None, error=None) -> FakeModels:
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    models = FakeModels(response, error)
    monkeypatch.setattr(ai_gemini, "_get_client", lambda key: SimpleNamespace(aio=SimpleNamespace(models=models)))
    return models


def gemini_response(parsed=ANALYSIS, text=None, block_reason=None, finish="STOP"):
    return SimpleNamespace(
        parsed=parsed, text=text, model_version="gemini-2.5-flash",
        prompt_feedback=SimpleNamespace(block_reason=block_reason) if block_reason else None,
        candidates=[SimpleNamespace(finish_reason=finish)],
    )


def test_endpoint_returns_gemini_analysis(client, monkeypatch):
    fake = use_fake_gemini(monkeypatch, gemini_response())
    body = client.post("/api/ai/analyze", json={"ticket": TICKET}).json()
    assert body["source"] == "gemini" and body["model"] == "gemini-2.5-flash"
    assert body["analysis"]["category"] == ANALYSIS.category

    call = fake.calls[0]
    assert call["model"] == ai.GEMINI_MODEL and "PO#384190" in call["contents"]
    assert call["config"].system_instruction == ai.SYSTEM_PROMPT
    assert call["config"].response_schema is TicketAnalysis


def test_text_is_used_when_parsed_is_missing(client, monkeypatch):
    use_fake_gemini(monkeypatch, gemini_response(parsed=None, text=ANALYSIS.model_dump_json()))
    assert client.post("/api/ai/analyze", json={"ticket": TICKET}).json()["analysis"]["priority"] == "Medium"


@pytest.mark.parametrize("response,status,message", [
    (gemini_response(parsed=None, text='{"category": "x"', finish="MAX_TOKENS"), 502, "cut off"),
    (gemini_response(parsed=None, block_reason="SAFETY"), 422, "declined"),
])
def test_unusable_gemini_answers(client, monkeypatch, response, status, message):
    use_fake_gemini(monkeypatch, response)
    r = client.post("/api/ai/analyze", json={"ticket": TICKET})
    assert r.status_code == status and message in r.json()["detail"]


def gemini_error(cls, code, message):
    return cls(code, {"error": {"code": code, "message": message, "status": "X"}})


@pytest.mark.parametrize("error,status,message", [
    (gemini_error(errors.ClientError, 429, "Quota exceeded"), 429, "free-tier daily quota"),
    (gemini_error(errors.ClientError, 400, "API key not valid. Please pass a valid API key."), 502, "key was rejected"),
    (gemini_error(errors.ClientError, 404, "models/x is not found"), 502, "GEMINI_MODEL"),
    (gemini_error(errors.ServerError, 503, "overloaded"), 502, "server problem"),
    (httpx.ConnectError("no route"), 503, "connect"),
])
def test_gemini_errors_become_clear_messages(client, monkeypatch, error, status, message):
    use_fake_gemini(monkeypatch, error=error)
    r = client.post("/api/ai/analyze", json={"ticket": TICKET})
    assert r.status_code == status and message in r.json()["detail"]


def test_real_gemini_sdk_builds_a_valid_request_and_parses_the_reply(client, monkeypatch):
    """Runs the actual google-genai SDK against a mock HTTP transport (no network)."""
    sent = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent["url"], sent["headers"], sent["body"] = str(request.url), request.headers, json.loads(request.content)
        return httpx.Response(200, json={
            "candidates": [{"content": {"role": "model", "parts": [{"text": ANALYSIS.model_dump_json()}]},
                            "finishReason": "STOP"}],
            "modelVersion": "gemini-2.5-flash",
        })

    real = genai.Client(api_key="g-key", http_options=types.HttpOptions(
        httpx_async_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))))
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    monkeypatch.setattr(ai_gemini, "_get_client", lambda key: real)

    r = client.post("/api/ai/analyze", json={"ticket": TICKET})
    assert r.status_code == 200, r.text
    assert r.json()["analysis"]["resolution_steps"] == ANALYSIS.resolution_steps

    body = sent["body"]
    assert f"models/{ai.GEMINI_MODEL}:generateContent" in sent["url"]
    assert sent["headers"]["x-goog-api-key"] == "g-key"
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    schema = body["generationConfig"].get("responseSchema") or body["generationConfig"].get("responseJsonSchema")
    assert "resolution_steps" in json.dumps(schema)
    assert "Oracle E-Business Suite" in body["systemInstruction"]["parts"][0]["text"]
