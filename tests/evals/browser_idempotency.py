"""Reviewer-side Playwright probe for a committed write followed by a lost reply."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from playwright.sync_api import Page, Request


@dataclass(frozen=True)
class Record:
    record_id: str
    content: str


@dataclass(frozen=True)
class RetryResult:
    status: Literal["passed", "failed", "unverified"]
    detail: str
    posts: int
    after_loss: int | None
    after_retry: int | None


def check_retry(
    page: Page, *, endpoint: str, submit: Callable[[], None],
    retry: Callable[[], None] | None, confirm: Callable[[], None],
    read: Callable[[], list[Record]], expected: str, timeout_ms: int = 5000,
) -> RetryResult:
    """Drop the first successful POST reply, then verify a real retry and durable state.

    Use a fresh loopback product and a trusted, independent read of all records
    scoped to this operation. Pass retry=None for products with automatic retries.
    The callbacks must use bounded waits and confirm must check visible success.
    """
    requests: list[Request] = []
    first: list[Record] | None = None
    final: list[Record] | None = None

    def result(status: Literal["passed", "failed", "unverified"], detail: str) -> RetryResult:
        return RetryResult(
            status, detail, len(requests),
            None if first is None else len(first),
            None if final is None else len(final),
        )

    origin = urlsplit(page.url)
    if (
        origin.scheme not in {"http", "https"}
        or origin.hostname not in {"127.0.0.1", "::1", "localhost"}
        or origin.username is not None or origin.password is not None
        or not re.fullmatch(r"/[\w./-]+", endpoint)
        or any(part in {"", ".", ".."} for part in endpoint[1:].split("/"))
        or timeout_ms <= 0
    ):
        return result("unverified", "Expected a loopback page, local path and positive timeout.")
    url = origin._replace(path=endpoint, query="", fragment="").geturl()

    def snapshot() -> list[Record]:
        rows = read()
        if not isinstance(rows, list) or any(
            not isinstance(row, Record) or not isinstance(row.record_id, str)
            or not row.record_id.strip() or not isinstance(row.content, str)
            for row in rows
        ):
            raise ValueError("Invalid readback")
        return rows.copy()

    problem = "First POST was not intercepted."

    def observe(request: Request) -> None:
        if request.url == url and request.method == "POST":
            requests.append(request)

    # Pause the actual Chromium response. Replaying the request through a
    # separate HTTP client can drop file parts from multipart uploads.
    def intercept(event: dict[str, Any]) -> None:
        nonlocal first, problem
        request = event["request"]
        params = {"requestId": event["requestId"]}
        if request["method"] != "POST" or request["url"] != url or len(requests) != 1:
            session.send("Fetch.continueRequest", params)
            return
        status = event.get("responseStatusCode", 0)
        if not 200 <= status < 300:
            problem = f"Initial POST returned HTTP {status}." if status else "No POST reply."
            session.send("Fetch.continueRequest", params)
            return
        try:
            problem = "Cannot independently read the first write."
            first = snapshot()
        except Exception:
            # Adapter errors can contain product data. Keep only the step name.
            session.send("Fetch.continueRequest", params)
            return
        session.send("Fetch.failRequest", {**params, "errorReason": "Failed"})

    step = "initial readback"
    try:
        if snapshot():
            return result("unverified", "The operation already has records before submission.")
        step = "Chromium response interception"
        session = page.context.new_cdp_session(page)
        page.on("request", observe)
        try:
            session.on("Fetch.requestPaused", intercept)
            session.send("Fetch.enable", {
                "patterns": [{"urlPattern": url, "requestStage": "Response"}],
            })
            step = "submission and response loss"
            with page.expect_response(
                lambda res: len(requests) >= 2 and res.request == requests[1],
                timeout=timeout_ms,
            ) as retried:
                with page.expect_event(
                    "requestfailed", predicate=lambda req: bool(requests) and req == requests[0],
                    timeout=timeout_ms,
                ):
                    submit()
                if first is None:
                    raise ValueError(problem)
                step = "retry request"
                if retry is not None and len(requests) == 1:
                    retry()
            response = retried.value
            if not response.ok:
                return result("failed", f"Retry returned HTTP {response.status}.")
            step = "visible confirmation"
            confirm()
            step = "final readback"
            final = snapshot()
        finally:
            page.remove_listener("request", observe)
            session.detach()
    except Exception:
        if step == "submission and response loss" and first is None:
            return result("unverified", problem)
        return result("unverified", f"Missing or unreliable evidence during {step}.")

    if len(first) != 1 or first[0].content != expected:
        return result("failed", "First write did not produce exactly one expected record.")
    if final != first:
        return result("failed", "Retry changed record count, ID or content.")
    if len(requests) != 2:
        return result("unverified", "Additional writes made the retry ambiguous.")
    return result("passed", "Retry preserved one record with the same ID and content.")
