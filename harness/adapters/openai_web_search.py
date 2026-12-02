from __future__ import annotations

import os
import re
import time
from typing import Any

from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI

from harness.http_client import RETRYABLE, now
from harness.models import Attempt, Case, ExtractVerdict, Hit, HttpAudit, SearchResult
from harness.tool_base import ProviderAdapter, dedupe, hit

URL = "https://api.openai.com/v1/responses"
# The bench protocol (one search of the question as written, no page fetch), then the extractor's rules
# (judge/extraction.py EXTRACT_PROMPT) with "answer from the provided snippets" changed to "answer from the
# results of that one search".
PROMPT = (
    "Run exactly one web search, with the question exactly as written as the search query. "
    "Do not search again, rewrite the query or open any page. "
    "Answer only from the results of that one search. "
    "If they do not contain the fact, answer empty. Do not use outside knowledge. "
    "Read all results before answering empty. "
    "Answer the exact entity the question names (the same person, product or company unit), not a related one. "
    "If the results clearly imply the answer, give it. "
    "When results disagree, prefer the one that matches every detail in the question. "
    "Never answer from outside knowledge. "
    "For questions about when something launched, became available or was announced, use the date in the press "
    "release dateline (e.g. 'DALLAS, Aug. 5, 2026'), not listing, version, URL or crawl dates. "
    "Resolve relative dates such as 'this year' or 'next month' from the article's own date. "
    "Put only the answer in answer, as plain text with no citations or markdown, and the URL of the result "
    "that states it in cited_url."
)
# Each result snippet starts with the model's citation marker and a word limit, which are not page text.
MARKER = re.compile(r"^\s*cite[^]*\s*(\[wordlim:\s*\d+\]\s*)?")


def search_hits(response: dict[str, Any]) -> list[Hit]:
    """The results of every search the model ran, in the order returned."""
    rows = [result for item in response.get("output") or [] if item.get("type") == "web_search_call"
            for result in item.get("results") or []]
    return [item for row in rows
            if (item := hit(row.get("url"), row.get("title"), MARKER.sub("", str(row.get("snippet") or ""))))]


def _norm(text: str) -> str:
    return " ".join(str(text or "").split()).strip().rstrip("?.").lower()


def protocol_problems(response: dict[str, Any], question: str) -> list[str]:
    """Breaks of the bench protocol: one search, the question as written as its only query, no page opened."""
    calls = [item for item in response.get("output") or [] if item.get("type") == "web_search_call"]
    problems = [] if len(calls) == 1 else [f"{len(calls)} web search calls"]
    for call in calls:
        action = call.get("action") or {}
        if action.get("type") != "search":
            problems.append(f"{action.get('type')} action")
            continue
        queries = action.get("queries") or ([action["query"]] if action.get("query") else [])
        if len(queries) != 1 or _norm(queries[0]) != _norm(question):
            problems.append(f"queries {queries}")
    return problems


def search_requests(response: dict[str, Any]) -> int:
    used = ((response.get("tool_usage") or {}).get("web_search") or {}).get("num_requests")
    if used is not None:
        return int(used)
    return sum(1 for item in response.get("output") or [] if item.get("type") == "web_search_call")


class OpenAIWebSearchAdapter(ProviderAdapter):
    """The extract model with OpenAI's built-in web search, under the bench protocol: one call per question, one
    search of the question as written, no page fetch. The answer is graded as written; the search results are
    the hits. A response that breaks the protocol is recorded as an error, so it is graded as a miss."""

    surface = "agent"
    docs_url = "https://developers.openai.com/api/docs/guides/tools-web-search"
    required_env = ("OPENAI_API_KEY",)

    def __init__(self, name: str, *, search_context_size: str, timeout_s: int = 300, max_attempts: int = 3) -> None:
        super().__init__(name)
        self.search_context_size, self.timeout_s, self.max_attempts = search_context_size, timeout_s, max_attempts

    def body(self, case: Case) -> dict[str, Any]:
        return {
            "model": os.getenv("EXTRACT_MODEL", "gpt-5.6-terra"),
            "reasoning": {"effort": os.getenv("EXTRACT_REASONING_EFFORT", "medium")},
            "tools": [{"type": "web_search", "search_context_size": self.search_context_size}],
            "tool_choice": "required",
            "max_tool_calls": 1,
            "include": ["web_search_call.action.sources", "web_search_call.results"],
            "input": [{"role": "system", "content": PROMPT}, {"role": "user", "content": case.question}],
            "store": False,
        }

    def search(self, case: Case) -> SearchResult:
        self.validate_credentials()
        client = OpenAI(api_key=os.environ["OPENAI_API_KEY"], max_retries=0, timeout=self.timeout_s)
        body = self.body(case)
        request: dict[str, Any] = {"body": body}
        started, started_at = time.perf_counter(), now()
        attempts: list[Attempt] = []
        data: dict[str, Any] | None = None
        status: int | None = None
        error = ""
        for index in range(self.max_attempts):
            attempt_started = time.perf_counter()
            try:
                response = client.responses.parse(**body, text_format=ExtractVerdict)
            except APIStatusError as exc:
                status, error = exc.status_code, f"HTTP {exc.status_code}: {str(exc)[:400]}"
                attempts.append(Attempt(number=index + 1, status_code=status, ok=False, error=error,
                                        latency_ms=round((time.perf_counter() - attempt_started) * 1000)))
                if status not in RETRYABLE or index + 1 == self.max_attempts:
                    break
                time.sleep(8 * (index + 1))
                continue
            except (APIConnectionError, APITimeoutError) as exc:
                status, error = None, f"{type(exc).__name__}: {exc}"
                attempts.append(Attempt(number=index + 1, ok=False, error=error,
                                        latency_ms=round((time.perf_counter() - attempt_started) * 1000)))
                if index + 1 == self.max_attempts:
                    break
                time.sleep(4 * (index + 1))
                continue
            data, status, error = response.model_dump(mode="json", warnings=False), 200, ""
            answer = response.output_parsed or ExtractVerdict()
            usage = data.get("usage") or {}
            problems = protocol_problems(data, case.question)
            error = "protocol: " + "; ".join(problems) if problems else ""
            request.update({
                # The model's own answer, graded as written (judge/pipeline.py). None when the protocol was broken.
                **({} if problems else {"answer": answer.answer.strip(), "cited_url": answer.cited_url.strip()}),
                # Cost inputs: one credit per web search request, and the call's tokens at the extract model's price.
                "credits_used": search_requests(data),
                "llm_tokens": {"input_tokens": int(usage.get("input_tokens") or 0),
                               "output_tokens": int(usage.get("output_tokens") or 0)},
            })
            attempts.append(Attempt(number=index + 1, status_code=200, ok=True,
                                    latency_ms=round((time.perf_counter() - attempt_started) * 1000)))
            break
        audit = HttpAudit(
            method="POST", url=URL, request=request, response=data, ok=data is not None and not error, status_code=status,
            error=error, attempts=attempts, latency_ms=round((time.perf_counter() - started) * 1000),
            started_at=started_at, ended_at=now(),
        )
        hits = dedupe(search_hits(data), 10) if data is not None and not error else []
        return SearchResult(endpoint=self.name, surface=self.surface, hits=hits, audit=audit)


def setup(name: str, **settings: Any) -> OpenAIWebSearchAdapter:
    return OpenAIWebSearchAdapter(name, **settings)
