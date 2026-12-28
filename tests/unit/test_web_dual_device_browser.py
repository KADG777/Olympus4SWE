"""Run both profiles in real Chromium, using only a disposable loopback service."""

from contextlib import contextmanager
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from tests.evals.dual_device import check_both


@contextmanager
def _start(folder, port):
    counter = folder / "starts"
    generation = int(counter.read_text()) + 1 if counter.exists() else 1
    counter.write_text(str(generation))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            if self.path == "/api/session":
                (folder / "session-read").touch()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"user":{"name":"wrong-session"}}')
                return
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(
                b'<meta name="viewport" content="width=device-width, initial-scale=1">'
                + '<span id="identity">林小满</span>'.encode()
                + f"<output>{generation}</output>".encode()
            )

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def _observe(visit):
    page = visit.page
    assert page.locator("output").inner_text() == "1"
    assert page.evaluate("navigator.maxTouchPoints > 0") == visit.mobile
    assert page.evaluate("[innerWidth, innerHeight]") == (
        [390, 844] if visit.mobile else [1360, 900]
    )
    return "first boot"


def _final(visit):
    visit.page.evaluate("sessionStorage.setItem('session', 'original')")
    visit.restart()
    assert visit.page.url == visit.base_url + "/"
    assert visit.page.locator("output").inner_text() == "2"
    assert visit.page.evaluate("sessionStorage.getItem('session')") == "original"
    return "persisted"


def _steps():
    return {**dict.fromkeys(range(1, 12), _observe), 12: _final}


def test_notes_adapter_rejects_mismatch_between_ui_and_actual_session(browser):
    # Import the optional Playwright adapter only when the browser fixture is available.
    from tests.evals.notes_journey import check_notes

    session_reads = []

    @contextmanager
    def start(folder, port):
        with _start(folder, port) as url:
            yield url
        session_reads.append((folder / "session-read").exists())

    report = check_notes(browser, start=start)
    assert session_reads == [True, True]
    assert report.status == "failed" and report.exit_code == 1
    assert "wrong-session" not in str(asdict(report))
    for device in report.devices:
        assert device.steps[0].status == "failed"
        assert all(step.status == "unverified" for step in device.steps[1:])


def test_dual_device_isolated_profiles_and_persistent_restart(browser):
    folders = []

    @contextmanager
    def start(folder, port):
        folders.append(folder)
        with _start(folder, port) as url:
            yield url

    report = check_both(browser, start=start, steps=_steps())
    assert report.status == "passed" and report.exit_code == 0
    assert report.criterion == "R07#3"
    assert [d.device for d in report.devices] == ["desktop", "mobile"]
    assert folders[0] == folders[1] != folders[2] == folders[3]
    assert not any(folder.exists() for folder in folders)
    for device in report.devices:
        assert [s.step for s in device.steps] == list(range(1, 13))
        assert all(s.status == "passed" and s.action and s.expected for s in device.steps)
        assert device.steps[-1].actual == "persisted"


@pytest.mark.parametrize("mode", ["assertion", "timeout", "empty", "missing", "no_restart"])
def test_dual_device_incomplete_or_failed_journey_never_passes(browser, mode):
    steps = _steps()

    def interrupt(visit):
        if visit.mobile:
            return _observe(visit)
        if mode == "assertion":
            raise AssertionError("private diagnostic")
        if mode == "timeout":
            raise TimeoutError("private diagnostic")
        return "   "

    steps[6] = interrupt
    if mode == "missing":
        del steps[6]
    if mode == "no_restart":
        steps[6] = steps[12] = _observe
    report = check_both(browser, start=_start, steps=steps)
    assert "private diagnostic" not in str(asdict(report))
    expected = "failed" if mode == "assertion" else "unverified"
    assert report.status == expected
    assert report.exit_code == (1 if mode == "assertion" else 2)
    desktop, mobile = report.devices
    where = 11 if mode == "no_restart" else 5
    assert desktop.steps[where].status == expected
    assert all(s.status == "unverified" for s in desktop.steps[where + 1 :])
    if mode in {"missing", "no_restart"}:
        assert mobile.steps[where].status == "unverified"
    else:
        assert all(s.status == "passed" for s in mobile.steps)


@pytest.mark.parametrize("wrong_origin", ["initial", "restart"])
def test_dual_device_rejects_unexpected_service_origin(browser, wrong_origin):
    @contextmanager
    def start(folder, port):
        if wrong_origin == "initial":
            yield "https://example.invalid"
        elif port:
            yield f"http://127.0.0.1:{port - 1}"
        else:
            with _start(folder, port) as url:
                yield url

    report = check_both(browser, start=start, steps=_steps())
    assert report.exit_code == 2
    for device in report.devices:
        assert device.steps[0 if wrong_origin == "initial" else 11].status == "unverified"
