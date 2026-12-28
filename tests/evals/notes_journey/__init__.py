"""Reviewer's adapter for the R02 city-notes demo. Requires the browser group."""

from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from playwright.sync_api import Browser

from tests.evals.dual_device import Action, Report, Start, Visit, check_both

from . import browse, identity, publish


def _actions(photos: list[str]) -> dict[int, Action]:
    # Each device starts at step 1. Only its own draft, images and notes carry forward.
    sessions: dict[bool, SimpleNamespace] = {}

    def bind(step: Callable[[SimpleNamespace], str]) -> Action:
        def perform(visit: Visit) -> str:
            if step is browse.step1:
                sessions[visit.mobile] = SimpleNamespace(
                    page=visit.page,
                    base_url=visit.base_url,
                    mobile=visit.mobile,
                    photos=photos,
                    title="桥边的雨天书摊",
                    initial_body="书摊旁有一棵桂花树。",
                    saved_body="桥边的书摊今天换了位置，沿河步行可达。",
                    restart=visit.restart,
                )
                visit.page.on("dialog", lambda dialog: dialog.accept())
            return step(sessions[visit.mobile])

        return perform

    return {
        1: bind(browse.step1),
        2: bind(browse.step2),
        3: bind(browse.step3),
        4: bind(browse.step4),
        5: bind(identity.step5),
        6: bind(identity.step6),
        7: bind(identity.step7),
        8: bind(identity.step8),
        9: bind(publish.step9),
        10: bind(publish.step10),
        11: bind(publish.step11),
        12: bind(publish.step12),
    }


def check_notes(browser: Browser, *, start: Start) -> Report:
    """Use two distinct local PNG fixtures. The reviewer supplies the trusted service."""
    with TemporaryDirectory() as temp:
        photos = []
        with browser.new_context() as fixtures:
            page = fixtures.new_page()
            for color, width in [("gold", 230), ("teal", 180)]:
                page.set_content(
                    f'<div style="background:{color};height:170px;width:{width}px"></div>'
                )
                filename = Path(temp) / f"{color}.png"
                page.locator("div").screenshot(path=str(filename))
                photos.append(str(filename))
        return check_both(browser, start=start, steps=_actions(photos))
