"""Connection to the Reusable Component Assistant (RCA): find existing components for a ticket.

RCA is a separate app (D:\\RU app\\reusable-component-assistant) with its own search index of the
company's reusable components. This module calls its HTTP API:
  GET /api/stats                       is it running? how many components?
  GET /api/search?q=...                hybrid keyword + semantic search (results are files)
  GET /api/files/{id}?preview_chars=0  component description and the component's other files
  GET /api/files/{id}/download         the file itself (RCA reads it from Oracle)

COMPONENTS_URL in Backend/.env sets where RCA runs (default http://127.0.0.1:8001); set it empty to
turn the feature off. If RCA isn't running, tickets are still analysed, just without components.

Only component names, types, modules, statuses and short descriptions are passed to the AI; file
contents (company code and documents) are never sent.
"""

import asyncio
import os
import re
from collections import OrderedDict

import httpx

from .models import ComponentFile, ReusableComponent, Ticket

DEFAULT_URL = "http://127.0.0.1:8001"
MAX_COMPONENTS = 5
QUERY_CHARS = 480  # RCA accepts up to 500
DESCRIPTION_CHARS = 300
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f]")  # RCA marks search hits with \x02 / \x03
_cache: "OrderedDict[str, list[ReusableComponent]]" = OrderedDict()
CACHE_SIZE = 500


class ComponentsUnavailable(Exception):
    """RCA is switched off, not running, or failed; the message is shown to the user."""


def base_url() -> str | None:
    url = os.getenv("COMPONENTS_URL", DEFAULT_URL).strip()
    return url.rstrip("/") or None


def client(timeout) -> httpx.AsyncClient:
    """An HTTP client for RCA. Tests replace this to talk to a fake RCA."""
    url = base_url()
    if not url:
        raise ComponentsUnavailable("The component library is switched off (COMPONENTS_URL is empty).")
    return httpx.AsyncClient(base_url=url, timeout=timeout)


def _clean(text) -> str:
    return _CONTROL.sub("", str(text or "")).strip()


async def status() -> dict:
    try:
        async with client(3) as http:
            stats = (await http.get("/api/stats")).raise_for_status().json()
        return {"available": True, "components": stats.get("components"), "reason": None}
    except ComponentsUnavailable as exc:
        return {"available": False, "components": None, "reason": str(exc)}
    except (httpx.HTTPError, ValueError):
        return {"available": False, "components": None,
                "reason": "The Reusable Component Assistant is not running (expected at "
                          f"{base_url()})."}


def ticket_query(ticket: Ticket) -> str:
    text = ". ".join(p for p in (ticket.subject.strip(), ticket.description.strip()) if p)
    return re.sub(r"\s+", " ", text)[:QUERY_CHARS]


async def _search(client: httpx.AsyncClient, query: str) -> list[dict]:
    """Gemini-assisted search first (better terms from long ticket text); plain search if that fails."""
    params = {"q": query, "size": 20, "hybrid": "true"}
    for nl in ("true", "false"):
        try:
            response = await client.get("/api/search", params={**params, "nl": nl})
        except httpx.TimeoutException:
            continue
        if response.status_code == 200:
            return response.json().get("results", [])
    raise ComponentsUnavailable("The component search failed.")


async def find_for_ticket(ticket: Ticket) -> list[ReusableComponent]:
    query = ticket_query(ticket)
    if not query:
        return []
    if query in _cache:
        _cache.move_to_end(query)
        return _cache[query]
    try:
        async with client(60) as http:
            hits = await _search(http, query)
            first_file: "OrderedDict[int, dict]" = OrderedDict()
            for hit in hits:  # results are files, best first; keep each component's best file
                first_file.setdefault(int(hit["component_id"]), hit)
                if len(first_file) == MAX_COMPONENTS:
                    break
            details = await asyncio.gather(
                *(http.get(f"/api/files/{hit['id']}", params={"preview_chars": 0}) for hit in first_file.values()),
                return_exceptions=True,
            )
    except httpx.HTTPError as exc:
        raise ComponentsUnavailable("The Reusable Component Assistant is not running "
                                    f"(expected at {base_url()}).") from exc

    found = []
    for (component_id, hit), detail in zip(first_file.items(), details):
        info = detail.json() if isinstance(detail, httpx.Response) and detail.status_code == 200 else {}
        files = [{"id": hit["id"], "file_name": hit.get("file_name"), "attachment_type": hit.get("attachment_type"),
                  "blob_bytes": hit.get("blob_bytes")}] + info.get("other_files", [])
        found.append(ReusableComponent(
            component_id=component_id,
            name=_clean(hit.get("comp_name")) or f"Component {component_id}",
            description=_clean(info.get("comp_description"))[:DESCRIPTION_CHARS],
            type=_clean(hit.get("comp_type")),
            module=_clean(hit.get("module")),
            status=_clean(hit.get("comp_status")),
            files=[ComponentFile(id=int(f["id"]), file_name=_clean(f.get("file_name")) or f"file_{f['id']}",
                                 attachment_type=_clean(f.get("attachment_type")), size_bytes=f.get("blob_bytes"))
                   for f in files],
        ))
    _cache[query] = found
    if len(_cache) > CACHE_SIZE:
        _cache.popitem(last=False)
    return found


def prompt_block(components: list[ReusableComponent]) -> str:
    """The component list as given to the AI: names and short descriptions only, never file contents."""
    if not components:
        return ""
    lines = []
    for c in components:
        attrs = " | ".join(x for x in (c.type, c.module, c.status) if x)
        lines.append(f"- {c.name} [{attrs}]" + (f": {c.description}" if c.description else ""))
    return ("\n\n<reusable_components>\nExisting components from the company's reusable component library that "
            "a search matched to this ticket. Some may not be relevant.\n" + "\n".join(lines) +
            "\n</reusable_components>")


def clear_cache() -> None:
    _cache.clear()
