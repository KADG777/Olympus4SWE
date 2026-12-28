"""Check a stale draft editor against another tab's committed changes."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from playwright.sync_api import Page


@dataclass(frozen=True)
class Draft:
    record_id: str
    title: str
    body: str


@dataclass(frozen=True)
class TabResult:
    status: Literal["passed", "failed", "unverified"]
    detail: str
    writer_status: int | None
    editor_status: int | None


def _checked(draft: Draft) -> Draft:
    if (
        not isinstance(draft, Draft) or not isinstance(draft.record_id, str)
        or not draft.record_id.strip() or not isinstance(draft.title, str)
        or not isinstance(draft.body, str)
    ):
        raise ValueError("Invalid draft observation")
    return draft


def check_tabs(
    first: Page, second: Page, *, endpoint: str,
    current: Callable[[Page], Draft], read: Callable[[], Draft],
    change_body: Callable[[Page, str], None], change_title: Callable[[Page, str], None],
    save: Callable[[Page], None], conflict: Callable[[Page], bool],
    new_body: str, new_title: str, reopen: Callable[[Page], None] | None = None,
    method: str = "PUT", timeout_ms: int = 5000,
) -> TabResult:
    """Start with two tabs on the same draft and a separate authoritative read.

    B commits a body change. A either reopens the draft without any local edits
    or submits a title change. Run the two scenarios on fresh fixtures.
    """
    writer: int | None = None
    editor: int | None = None

    def result(status: Literal["passed", "failed", "unverified"], detail: str) -> TabResult:
        return TabResult(status, detail, writer, editor)

    origin, other = urlsplit(first.url), urlsplit(second.url)
    if (
        first is second or first.context != second.context
        or origin.scheme not in {"http", "https"}
        or origin.hostname not in {"127.0.0.1", "::1", "localhost"}
        or origin.username is not None or origin.password is not None
        or (origin.scheme, origin.netloc) != (other.scheme, other.netloc)
        or not re.fullmatch(r"/[\w./-]+", endpoint)
        or any(part in {"", ".", ".."} for part in endpoint[1:].split("/"))
        or method not in {"PUT", "PATCH", "POST"} or timeout_ms <= 0
    ):
        return result("unverified", "Expected two same-context loopback tabs and a local write.")
    url = origin._replace(path=endpoint, query="", fragment="").geturl()

    def commit(page: Page) -> int:
        with page.expect_response(
            lambda response: response.url == url and response.request.method == method,
            timeout=timeout_ms,
        ) as received:
            save(page)
        return received.value.status

    step = "initial state"
    try:
        initial = _checked(read())
        if _checked(current(first)) != initial or _checked(current(second)) != initial:
            return result("unverified", "Both editors must open the same initial draft.")
        if new_body == initial.body or (reopen is None and new_title == initial.title):
            return result("unverified", "The test requires distinct edits.")

        step = "B's body change"
        latest = replace(initial, body=new_body)
        change_body(second, new_body)
        if _checked(current(second)) != latest:
            return result("unverified", "B did not enter the intended change.")
        writer = commit(second)
        if not 200 <= writer < 300 or _checked(read()) != latest:
            return result("unverified", "Cannot establish B's committed version.")

        if reopen is not None:
            step = "reopening A"
            reopen(first)
            visible = _checked(current(first))
            if _checked(read()) != latest:
                return result("failed", "Reopening A changed B's saved draft.")
            if visible != latest:
                return result("failed", "A reopened stale content while the server was current.")
            return result("passed", "A reopened B's latest saved draft.")

        step = "A's title change"
        before = _checked(current(first))
        if before not in (initial, latest):
            return result("unverified", "A no longer shows a known version of this draft.")
        change_title(first, new_title)
        local = _checked(current(first))
        if local != replace(before, title=new_title):
            return result("unverified", "A did not enter a title-only change.")
        editor = commit(first)
        if editor in {409, 412}:
            step = "conflict feedback"
            if not conflict(first):
                return result("failed", "Conflict was not explained to the user.")
            retained = _checked(current(first))
            if retained.record_id != local.record_id or retained.title != local.title:
                return result("failed", "The conflict discarded A's input.")
            step = "conflict readback"
            if _checked(read()) != latest:
                return result("failed", "A conflicting write changed B's saved version.")
            return result("passed", "Conflict shown, local input and server version preserved.")
        if not 200 <= editor < 300:
            return result("failed", "A's submission neither succeeded nor reported a conflict.")
        step = "merged draft readback"
        saved = _checked(read())
        if saved.record_id != initial.record_id:
            return result("failed", "Saving A changed the draft identity.")
        if saved.body != latest.body:
            return result("failed", "Saving A overwrote B's committed body.")
        if saved.title != new_title:
            return result("failed", "Saving A did not persist the new title.")
        return result("passed", "The same draft contains A's title and B's body.")
    except Exception:
        # Do not include exception text: adapters may mention private content.
        return result("unverified", f"Missing or unreliable evidence during {step}.")
