from types import SimpleNamespace

import anthropic
import httpx2 as httpx  # the anthropic SDK (2.x) is built on httpx2
import pytest

from app import ai
from app.models import Ticket, TicketAnalysis

TICKET = {"row": 5, "id": "T-0004", "subject": "Problem with PO Extract",
          "description": "I have been receiving errors printing PO#384190.", "other_fields": {"Priority": "High"}}

ANALYSIS = TicketAnalysis(
    category="Oracle EBS - Purchasing", priority="Medium", summary="PO print fails.",
    likely_root_cause="Template error.", resolution_steps=["Check the request log."],
    questions_for_user=[], confidence="medium",
)


class FakeMessages:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    async def parse(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


def use_fake_claude(monkeypatch, response=None, error=None) -> FakeMessages:
    monkeypatch.setenv("AI_MODE", "claude")
    messages = FakeMessages(response, error)
    monkeypatch.setattr(ai, "_get_client", lambda: SimpleNamespace(beta=SimpleNamespace(messages=messages)))
    return messages


def ok_response(**overrides):
    fields = {"stop_reason": "end_turn", "parsed_output": ANALYSIS, "model": "claude-opus-5-5"} | overrides
    return SimpleNamespace(**fields)


def api_error(cls, status, body=None):
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx.Response(status, request=request), body=body)


CREDIT_BODY = {"type": "error", "error": {"type": "invalid_request_error",
                                          "message": "Your credit balance is too low to access the Anthropic API."}}


# ---- mode selection -------------------------------------------------------------------

def test_demo_mode_without_a_key():
    s = ai.status()
    assert s.mode == "demo" and "GEMINI_API_KEY" in s.reason


def test_claude_mode_with_a_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    assert ai.status().mode == "claude"


def test_gemini_mode_with_only_a_gemini_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    s = ai.status()
    assert s.mode == "gemini" and s.model == ai.GEMINI_MODEL


def test_claude_is_preferred_when_both_keys_are_set(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    assert ai.status().mode == "claude"


def test_ai_provider_picks_gemini_even_with_a_claude_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    assert ai.status().mode == "gemini"


def test_ai_provider_gemini_without_its_key_falls_back_to_demo_and_says_why(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    s = ai.status()
    assert s.mode == "demo" and "GEMINI_API_KEY is not set" in s.reason


@pytest.mark.parametrize("var", ["AI_PROVIDER", "AI_MODE"])
def test_demo_setting_overrides_the_keys(monkeypatch, var):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv(var, "demo")
    assert ai.status().mode == "demo"


# ---- demo answers ---------------------------------------------------------------------

@pytest.mark.parametrize("subject,description,category", [
    ("ASN charges 12.16.2026.xlsx", "MCX is claiming missing ASN for 850 PO.", "EDI / ASN"),
    ("Problem with PO Extract", "Errors printing PO#384190.", "Oracle EBS - Purchasing"),
    ("Oracle - Ship stage lanes empty but unavailable", "Lanes 62 and 57 unavailable.", "Oracle EBS - Shipping / WMS"),
    ("Gross Sales Item / Org SPE in SIOP Export Petmate report", "Different Gross $.", "Reporting / Analytics"),
    ("Something odd", "It just behaves strangely.", "General IT"),
])
def test_demo_categories_for_the_users_tickets(subject, description, category):
    a = ai.demo_analysis(Ticket(row=2, id="T-1", subject=subject, description=description))
    assert a.category == category
    assert a.summary.startswith("DEMO ANSWER") and a.confidence == "low" and a.resolution_steps


# ---- Claude path (fake client) --------------------------------------------------------

def test_endpoint_returns_claude_analysis(client, monkeypatch):
    fake = use_fake_claude(monkeypatch, ok_response())
    r = client.post("/api/ai/analyze", json={"ticket": TICKET})
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "claude" and body["model"] == "claude-opus-5-5" and body["ticket_id"] == "T-0004"
    assert body["analysis"]["category"] == "Oracle EBS - Purchasing"

    call = fake.calls[0]
    assert call["model"] == ai.MODEL and call["output_format"] is TicketAnalysis
    assert call["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in call["betas"]
    prompt = call["messages"][0]["content"]
    assert "PO#384190" in prompt and "Priority: High" in prompt and "<subject>Problem with PO Extract</subject>" in prompt


def test_endpoint_in_demo_mode(client, monkeypatch):
    monkeypatch.setenv("AI_MODE", "demo")
    body = client.post("/api/ai/analyze", json={"ticket": TICKET}).json()
    assert body["source"] == "demo" and body["model"] is None


def test_status_endpoint(client, monkeypatch):
    monkeypatch.setenv("AI_MODE", "demo")
    assert client.get("/api/ai/status").json()["mode"] == "demo"


def test_empty_ticket_is_rejected(client):
    r = client.post("/api/ai/analyze", json={"ticket": {"row": 2, "id": "T-1"}})
    assert r.status_code == 400


def test_long_fields_are_clipped(monkeypatch, client):
    fake = use_fake_claude(monkeypatch, ok_response())
    client.post("/api/ai/analyze", json={"ticket": TICKET | {"description": "x" * 50_000}})
    assert len(fake.calls[0]["messages"][0]["content"]) < ai.MAX_FIELD_CHARS + 1_000


@pytest.mark.parametrize("response,status,message", [
    (ok_response(stop_reason="refusal", parsed_output=None), 422, "declined"),
    (ok_response(stop_reason="max_tokens", parsed_output=None), 502, "incomplete"),
])
def test_unusable_answers(client, monkeypatch, response, status, message):
    use_fake_claude(monkeypatch, response)
    r = client.post("/api/ai/analyze", json={"ticket": TICKET})
    assert r.status_code == status and message in r.json()["detail"]


def test_real_sdk_builds_a_valid_request_and_parses_the_reply(client, monkeypatch):
    """Runs the actual anthropic SDK against a mock HTTP transport (no network, no key)."""
    import json

    sent = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent["url"], sent["headers"], sent["body"] = str(request.url), request.headers, json.loads(request.content)
        return httpx.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": ANALYSIS.model_dump_json()}],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 10},
        })

    real = anthropic.AsyncAnthropic(api_key="test-key", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    monkeypatch.setenv("AI_MODE", "claude")
    monkeypatch.setattr(ai, "_get_client", lambda: real)

    r = client.post("/api/ai/analyze", json={"ticket": TICKET})
    assert r.status_code == 200, r.text
    assert r.json()["analysis"]["resolution_steps"] == ["Check the request log."]

    body = sent["body"]
    assert sent["url"].endswith("/v1/messages")
    assert "server-side-fallback-2026-07-01" in sent["headers"]["anthropic-beta"]
    assert body["model"] == ai.MODEL and body["fallbacks"] == "default"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert set(body["output_config"]["format"]["schema"]["required"]) >= {"category", "priority", "resolution_steps"}
    assert "thinking" not in body and "temperature" not in body


@pytest.mark.parametrize("error,status,message", [
    (api_error(anthropic.AuthenticationError, 401), 502, "key was rejected"),
    (api_error(anthropic.RateLimitError, 429), 429, "rate limit"),
    (api_error(anthropic.InternalServerError, 500), 502, "error (500)"),
    (api_error(anthropic.BadRequestError, 400, CREDIT_BODY), 502, "error (400): Your credit balance is too low"),
    (anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com")), 503, "connect"),
])
def test_api_errors_become_clear_messages(client, monkeypatch, error, status, message):
    use_fake_claude(monkeypatch, error=error)
    r = client.post("/api/ai/analyze", json={"ticket": TICKET})
    assert r.status_code == status and message in r.json()["detail"]
