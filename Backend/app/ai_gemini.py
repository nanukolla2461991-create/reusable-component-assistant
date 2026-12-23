"""Google Gemini provider: same prompt and same TicketAnalysis schema as the Claude provider."""

from google import genai
from google.genai import errors, types
from pydantic import ValidationError

from .ai import AIError
from .models import Ticket, TicketAnalysis

_clients: dict[str, genai.Client] = {}


def _get_client(api_key: str) -> genai.Client:
    if api_key not in _clients:
        _clients.clear()  # the key changed: drop the old client
        _clients[api_key] = genai.Client(api_key=api_key, http_options=types.HttpOptions(
            timeout=180_000,
            # Retry temporary server trouble ("high demand" 503s are common on the free tier). 429 quota
            # errors are not retried here: the free-tier daily quota won't recover in seconds.
            retry_options=types.HttpRetryOptions(attempts=4, initial_delay=2, max_delay=20,
                                                 http_status_codes=[500, 502, 503, 504]),
        ))
    return _clients[api_key]


async def analyze_with_gemini(ticket: Ticket, api_key: str, model: str, system_prompt: str,
                              prompt: str) -> tuple[TicketAnalysis, str]:
    try:
        response = await _get_client(api_key).aio.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                response_schema=TicketAnalysis,
            ),
        )
    except errors.ClientError as exc:
        raise _client_error(exc, model) from exc
    except errors.ServerError as exc:
        raise AIError(f"The Gemini API had a server problem ({exc.code}). Try again shortly.", 502) from exc
    except errors.APIError as exc:
        raise AIError(f"The Gemini API returned an error ({exc.code}): {exc.message}", 502) from exc
    except Exception as exc:  # network failures surface as transport exceptions
        raise AIError("Could not connect to the Gemini API. Check the internet connection.", 503) from exc

    feedback = response.prompt_feedback
    if feedback is not None and feedback.block_reason:
        raise AIError(f"Gemini declined to analyse this ticket ({feedback.block_reason}).", 422)

    analysis = response.parsed
    if not isinstance(analysis, TicketAnalysis):
        try:
            analysis = TicketAnalysis.model_validate_json(response.text or "")
        except ValidationError as exc:
            finish = response.candidates[0].finish_reason if response.candidates else None
            hint = " (the answer was cut off)" if str(finish).endswith("MAX_TOKENS") else ""
            raise AIError(f"Gemini's answer was incomplete{hint}. Try again.", 502) from exc
    return analysis, response.model_version or model


def _client_error(exc: errors.ClientError, model: str) -> AIError:
    message = exc.message or ""
    if exc.code == 429:
        return AIError("Gemini rate limit or free-tier daily quota reached. Wait a minute (or until tomorrow) "
                       "and try again.", 429)
    if exc.code in (401, 403) or "API key" in message:
        return AIError("The Gemini API key was rejected. Check GEMINI_API_KEY in Backend/.env.", 502)
    if exc.code == 404:
        return AIError(f"Gemini model '{model}' was not found. Set GEMINI_MODEL in Backend/.env.", 502)
    return AIError(f"The Gemini API returned an error ({exc.code}): {message}", 502)
