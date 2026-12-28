"""Two Chromium editors sharing one draft on a loopback HTTP server."""

import json
from dataclasses import asdict, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from tests.evals.browser_concurrency import Draft, check_tabs

_ENDPOINT = "/api/drafts/1"
_INITIAL = Draft("1", "original title", "original body")
_PAGE = b"""
<input id="record_id" readonly><input id="title"><textarea id="body"></textarea>
<button id="save">Save</button><button id="reopen">Reopen</button>
<output></output>
<script>
const endpoint = '/api/drafts/1';
const mode = 'MODE';
const field = key => document.getElementById(key);
const output = document.querySelector('output');
const display = row => Object.entries(row).forEach(([key, value]) => field(key).value = value);
display(INITIAL);
field('reopen').onclick = async () => {
    const latest = await (await fetch(endpoint)).json();
    if (mode !== 'cached') display(latest);
    output.textContent = 'Opened';
};
field('save').onclick = async () => {
    // An unrelated GET at the same URL must not count as a successful write.
    await fetch(endpoint);
    const row = {record_id:field('record_id').value, title:field('title').value,
                 body:field('body').value};
    const reply = await fetch(endpoint, {method:'PUT', body:JSON.stringify(row)});
    if (reply.ok) output.textContent = 'Saved';
    else {
        if (mode === 'lost_input') field('title').value = '';
        output.textContent = mode === 'silent' ? 'Saved' : 'Version conflict';
    }
};
</script>
"""


@pytest.fixture
def editors(browser, mode):
    persisted = _INITIAL
    writes = []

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
            if self.path == _ENDPOINT:
                return self.reply(200, json.dumps(asdict(persisted)).encode())
            if self.path not in {"/", "/other"}:
                return self.reply(404)
            row = persisted if self.path == "/" else replace(persisted, record_id="2")
            page = _PAGE.replace(b"INITIAL", json.dumps(asdict(row)).encode())
            self.reply(200, page.replace(b"MODE", mode.encode()), "text/html")

        def do_PUT(self):
            nonlocal persisted
            if self.path != _ENDPOINT:
                return self.reply(404)
            incoming = Draft(**json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            writes.append(incoming)
            if len(writes) == 1 or mode == "overwrite":
                persisted = incoming
            elif mode in {"conflict", "silent", "lost_input", "false_conflict"}:
                if mode == "false_conflict":
                    persisted = incoming
                return self.reply(409)
            elif mode == "precondition":
                return self.reply(412)
            elif mode == "error":
                return self.reply(500)
            elif mode != "ignore":
                persisted = replace(persisted, title=incoming.title)
                if mode == "wrong_id":
                    persisted = replace(persisted, record_id="2")
            self.reply(200)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            context = browser.new_context(service_workers="block")
            context.set_default_timeout(2000)
            first, second = context.new_page(), context.new_page()
            first.goto(url)
            second.goto(url + ("/other" if mode == "mismatch" else "/"))
            yield first, second, url, writes
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize(("mode", "status"), [
    ("fresh", "passed"),
    ("cached", "failed"),
    ("merge", "passed"),
    ("overwrite", "failed"),
    ("ignore", "failed"),
    ("wrong_id", "failed"),
    ("conflict", "passed"),
    ("precondition", "passed"),
    ("silent", "failed"),
    ("lost_input", "failed"),
    ("false_conflict", "failed"),
    ("error", "failed"),
    ("mismatch", "unverified"),
    ("unreadable", "unverified"),
])
def test_draft_tabs(editors, mode, status):
    first, second, url, writes = editors

    def current(page):
        fields = ("record_id", "title", "body")
        return Draft(*(page.locator("#" + key).input_value() for key in fields))

    def read():
        if mode == "unreadable" and len(writes) == 2:
            raise OSError("private adapter diagnostic")
        response = first.request.get(url + _ENDPOINT, timeout=2000)
        assert response.ok
        return Draft(**response.json())

    def reopen(page):
        page.locator("#reopen").click()
        page.get_by_text("Opened", exact=True).wait_for()

    def conflict(page):
        output = page.locator("output:not(:empty)")
        output.wait_for()
        return output.inner_text() == "Version conflict"

    opening = mode in {"fresh", "cached"}
    result = check_tabs(
        first, second, endpoint=_ENDPOINT, current=current, read=read,
        change_body=lambda page, text: page.locator("#body").fill(text),
        change_title=lambda page, text: page.locator("#title").fill(text),
        save=lambda page: page.locator("#save").click(), conflict=conflict,
        new_body="B's body", new_title="A's title", reopen=reopen if opening else None,
        timeout_ms=2500,
    )
    assert result.status == status, result.detail
    diagnosis = {
        "cached": "stale content",
        "overwrite": "overwrote",
        "ignore": "new title",
        "wrong_id": "identity",
    }
    if mode in diagnosis:
        assert diagnosis[mode] in result.detail
    if mode in {"conflict", "precondition"}:
        assert result.writer_status == 200
        assert result.editor_status == (409 if mode == "conflict" else 412)
    assert "private adapter diagnostic" not in result.detail
    if mode == "mismatch":
        assert not writes
    else:
        expected = [replace(_INITIAL, body="B's body")]
        if not opening:
            expected.append(replace(_INITIAL, title="A's title"))
        assert writes == expected
