"""Exercise the lost-reply check with Chromium and a real loopback write endpoint."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from tests.evals.browser_idempotency import Record, check_retry

_PAGE = b"""
<button>Save</button><output></output>
<script>
const button = document.querySelector('button');
const output = document.querySelector('output');
const endpoint = 'ENDPOINT';
const mode = 'MODE';
let retried = false;
async function save() {
    // A read at the exact same URL must not consume the injected failure.
    await fetch(endpoint);
    if (mode === 'missing' || (mode === 'fake' && output.textContent === 'Retry')) {
        output.textContent = 'Saved';
        return;
    }
    try {
        let body = 'new note';
        if (mode === 'upload') {
            body = new FormData();
            const file = new File([new Uint8Array([0,255,42,128])], 'evidence.bin');
            body.append('image', file);
        }
        const reply = await fetch(endpoint, {method:'POST', body});
        output.textContent = reply.ok ? 'Saved' : 'Rejected';
    } catch {
        output.textContent = 'Retry';
        if (['automatic', 'rejected_auto'].includes(mode) && !retried) {
            retried = true;
            await save();
        }
    }
}
button.onclick = save;
</script>
"""


@pytest.fixture
def product(endpoint, mode):
    rows = [["old", "new note"]] if mode == "dirty" else []
    posts = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, body=b"", mime="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/":
                page = _PAGE.replace(b"ENDPOINT", endpoint.encode()).replace(b"MODE", mode.encode())
                self.reply(200, page, "text/html")
            elif self.path in {endpoint, "/records"}:
                self.reply(200, json.dumps(rows).encode())
            else:
                self.reply(404)

        def do_POST(self):
            if self.path != endpoint:
                return self.reply(404)
            payload = self.rfile.read(int(self.headers["Content-Length"]))
            if mode == "upload":
                if bytes([0, 255, 42, 128]) not in payload:
                    return self.reply(400)
                text = "new note"
            else:
                text = payload.decode()
            posts.append(text)
            if mode.startswith("rejected") or (mode == "retry_error" and len(posts) == 2):
                return self.reply(503)
            if not rows or mode == "duplicate":
                rows.append([str(len(rows) + 1), text])
            elif mode == "replace":
                rows[0][0] = "different-id"
            elif mode == "overwrite":
                rows[0][1] = "different content"
            self.reply(201)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", posts
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize(("endpoint", "mode", "status"), [
    ("/api/drafts", "normal", "passed"),
    ("/api/notes", "normal", "passed"),
    ("/api/drafts", "duplicate", "failed"),
    ("/api/notes", "duplicate", "failed"),
    ("/api/drafts", "replace", "failed"),
    ("/api/drafts", "overwrite", "failed"),
    ("/api/notes", "retry_error", "failed"),
    ("/api/notes", "automatic", "passed"),
    ("/api/notes", "upload", "passed"),
    ("/api/drafts", "dirty", "unverified"),
    ("/api/drafts", "rejected", "unverified"),
    ("/api/notes", "rejected_auto", "unverified"),
    ("/api/drafts", "unreadable", "unverified"),
    ("/api/notes", "final_unreadable", "unverified"),
    ("/api/notes", "missing", "unverified"),
    ("/api/notes", "fake", "unverified"),
])
def test_retry(browser, product, endpoint, mode, status):
    from playwright.sync_api import expect

    url, posts = product
    page = browser.new_page(service_workers="block")
    page.set_default_timeout(2000)
    page.goto(url)
    button = page.get_by_role("button", name="Save")
    output = page.locator("output")
    snapshots = []
    forwarded = []

    def observe(route):
        forwarded.append(route.request.method)
        route.continue_()

    def read():
        snapshots.append(len(posts))
        if (mode == "unreadable" and posts) or (mode == "final_unreadable" and len(posts) == 2):
            raise OSError("private adapter diagnostic")
        response = page.request.get(url + "/records", timeout=2000)
        assert response.ok
        return [Record(*row) for row in response.json()]

    def retry():
        expect(output).to_have_text("Retry", timeout=2000)
        button.click()

    page.route(url + endpoint, observe)
    result = check_retry(
        page, endpoint=endpoint, submit=button.click,
        retry=None if mode in {"automatic", "rejected_auto"} else retry,
        confirm=lambda: expect(output).to_have_text("Saved", timeout=2000),
        read=read, expected="new note", timeout_ms=1000 if status == "unverified" else 3000,
    )
    assert result.status == status, result.detail
    assert "private adapter diagnostic" not in result.detail
    if status != "unverified" or mode == "final_unreadable":
        assert posts == ["new note", "new note"]
        assert result.posts == 2 and result.after_loss == 1
        if mode in {"retry_error", "final_unreadable"}:
            assert result.after_retry is None
        else:
            assert result.after_retry == (2 if mode == "duplicate" else 1)
        assert forwarded == ["GET", "POST", "GET", "POST"]
        assert snapshots == ([0, 1] if mode == "retry_error" else [0, 1, 2])
    else:
        assert len(posts) == (0 if mode in {"dirty", "missing"} else 1)
    if mode.startswith("rejected"):
        expect(output).to_have_text("Rejected")
        assert "503" in result.detail
        assert len(posts) == 1

    # The caller's route must survive, even on early exit without an injected POST.
    forwarded.clear()
    response = page.evaluate(
        "async path => (await fetch(path, {method:'POST', body:'cleanup'})).status", endpoint
    )
    expected = 503 if mode.startswith("rejected") else 201
    assert response == (400 if mode == "upload" else expected)
    assert forwarded == ["POST"]


def test_probe_requires_loopback_and_a_local_path(browser):
    page = browser.new_page()
    page.route("http://127.0.0.1/", lambda route: route.fulfill(body="local test"))
    for endpoint in ("/api/drafts", "//example.org/api/drafts", "/api/../notes"):
        if endpoint.startswith("//"):
            page.goto("http://127.0.0.1/")
        result = check_retry(
            page, endpoint=endpoint, submit=pytest.fail, retry=None,
            confirm=pytest.fail, read=pytest.fail, expected="new note",
        )
        assert result.status == "unverified" and result.posts == 0
