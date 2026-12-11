"""Optional Chrome regressions using an isolated app and fixture API.

Run: uv run --extra dev --with playwright pytest -q tests/test_loading_browser.py
Requires Google Chrome installed; Playwright is not an app dependency.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import socket
import threading
from pathlib import Path

import httpx
import pytest
import uvicorn

playwright = pytest.importorskip("playwright.sync_api")

from fencer_schedules.app import create_app
from fencer_schedules.config import Settings
from fencer_schedules.db import Store
from fencer_schedules.fencing_api import FencingApi

FIXTURES = Path(__file__).parent / "fixtures" / "api"
PREFIX = "__loading_snapshot__"
OBSERVER = """
(() => {
  let duplicateAllowed = null;
  setInterval(() => {
    const d = document.getElementById('request-loading');
    if (!d?.open) return;
    if (duplicateAllowed === null) {
      duplicateAllowed = document.querySelector('form[aria-busy="true"]').dispatchEvent(
        new SubmitEvent('submit', {bubbles: true, cancelable: true}));
    }
    const box = d.getBoundingClientRect();
    console.debug('__loading_snapshot__' + JSON.stringify({
      open: d.open, visible: box.width > 0 && box.height > 0,
      title: document.getElementById('request-loading-title').textContent,
      detail: document.getElementById('request-loading-detail').textContent,
      detailHidden: document.getElementById('request-loading-detail').hidden,
      hint: document.getElementById('request-loading-hint').textContent,
      hintHidden: document.getElementById('request-loading-hint').hidden,
      focus: document.activeElement.id, duplicateAllowed,
      left: box.left, right: box.right, overflow: document.documentElement.scrollWidth > innerWidth,
      animation: getComputedStyle(d.querySelector('.loading-spinner')).animationName
    }));
  }, 50);
})();
"""


@pytest.mark.parametrize("width", [390, 1280])
def test_loading_feedback_in_browser(tmp_path: Path, width: int) -> None:
    fail_refresh = False
    hold_path = None
    release = threading.Event()
    arrived = threading.Event()
    requests = []

    def upstream(request: httpx.Request) -> httpx.Response:
        if fail_refresh:
            return httpx.Response(503, json={"detail": "Test API unavailable"})
        path = request.url.path
        if path == "/v1/tournaments":
            name = "search_trick.json"
        elif path.startswith("/v1/askfred/tournaments/"):
            name = "trick_tournament.json"
        elif path.endswith("/entries"):
            name = "trick_usfa_entries.json"
        elif path.endswith("/results"):
            return httpx.Response(200, json={"fetched_at": "2026-08-19T12:00:00Z", "items": []})
        else:
            raise AssertionError(f"Unexpected test API path: {path}")
        return httpx.Response(200, json=json.loads((FIXTURES / name).read_text()))

    settings = Settings(database_path=tmp_path / "browser.db", club_aliases=["Elite FC"])
    with httpx.Client(transport=httpx.MockTransport(upstream)) as transport:
        api = FencingApi("http://api.test", "test-key", client=transport)
        app = create_app(settings=settings, store=Store(settings.database_path), api=api)

        @app.middleware("http")
        async def delay_navigation(request, call_next):
            requests.append((request.method, request.url.path))
            if request.url.path == hold_path:
                arrived.set()
                assert await asyncio.to_thread(release.wait, 20), "Browser did not release the test request"
            return await call_next(request)

        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="critical"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            with playwright.sync_playwright() as p:
                browser = p.chromium.launch(channel="chrome", headless=True)
                try:
                    page = browser.new_page(viewport={"width": width, "height": 844})
                    page.set_default_timeout(7000)
                    page.add_init_script(OBSERVER)
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(base)
                    cdp = page.context.new_cdp_session(page)
                    dialog = page.locator("#request-loading")
                    playwright.expect(dialog).not_to_be_visible()

                    def snapshot_matches(message, title, long_wait=False):
                        if not message.text.startswith(PREFIX):
                            return False
                        snapshot = json.loads(message.text[len(PREFIX):])
                        return snapshot["title"] == title and (not long_wait or not snapshot["hintHidden"])

                    def begin(locator, title):
                        release.clear()
                        arrived.clear()
                        # During native navigation Chrome defers remote DOM reads.
                        # Observe the waiting document from a preinstalled timer.
                        with page.expect_console_message(predicate=lambda m: snapshot_matches(m, title)) as observed:
                            locator.click(no_wait_after=True)
                        assert arrived.wait(5)
                        snapshot = json.loads(observed.value.text[len(PREFIX):])
                        assert snapshot["open"] and snapshot["visible"]
                        assert snapshot["duplicateAllowed"] is False
                        assert snapshot["focus"] == "request-loading-title"
                        return snapshot

                    # Native GET query survives submission.
                    hold_path = "/search"
                    page.get_by_role("searchbox").fill("trick")
                    pending = begin(page.get_by_role("button", name="Search", exact=True), "Searching tournaments…")
                    assert pending["detailHidden"]
                    release.set()
                    playwright.expect(page.locator(".hit").first).to_be_visible()
                    assert "q=trick" in page.url
                    playwright.expect(dialog).not_to_be_visible()

                    # Native POST, name, delayed hint, duplicate guard, and layout.
                    hold_path = page.locator(".results form").first.get_attribute("action")
                    tournament_name = page.locator(".hit strong").first.text_content()
                    pending = begin(page.locator(".hit").first, "Loading tournament…")
                    assert pending["detail"] == tournament_name and pending["hintHidden"]
                    observed = page.wait_for_event(
                        "console", timeout=12000,
                        predicate=lambda m: snapshot_matches(m, "Loading tournament…", long_wait=True),
                    )
                    pending = json.loads(observed.text[len(PREFIX):])
                    assert pending["hint"] == "Large tournaments can take a minute or two."
                    assert pending["left"] >= 0 and pending["right"] <= width and not pending["overflow"]
                    screenshots = Path(os.environ.get("FENCER_LOADING_SCREENSHOTS", str(tmp_path)))
                    screenshots.mkdir(parents=True, exist_ok=True)
                    shot = cdp.send("Page.captureScreenshot", {"format": "png"})
                    (screenshots / f"loading-{width}.png").write_bytes(base64.b64decode(shot["data"]))
                    assert requests.count(("POST", hold_path)) == 1
                    release.set()
                    page.wait_for_url("**/schedule")
                    playwright.expect(dialog).not_to_be_visible()

                    # Success and failure both dismiss the panel and show feedback.
                    for fail in (False, True):
                        fail_refresh = fail
                        hold_path = "/schedule/refresh"
                        pending = begin(page.get_by_role("button", name="Refresh", exact=True), "Updating start list…")
                        assert pending["detail"] == tournament_name
                        release.set()
                        playwright.expect(page.locator(".flash")).to_contain_text(
                            "Could not refresh the start list" if fail else "Start list updated."
                        )
                        playwright.expect(dialog).not_to_be_visible()

                    # Saved opens use the same feedback and respect reduced motion.
                    page.goto(base)
                    page.emulate_media(reduced_motion="reduce")
                    hold_path = page.locator(".saved-open").first.get_attribute("action")
                    pending = begin(page.locator(".saved-open button").first, "Loading tournament…")
                    assert pending["animation"] == "none"
                    release.set()
                    page.wait_for_url("**/schedule")

                    # Exercise lifecycle reset without starting another navigation.
                    page.evaluate("""() => {
                      document.addEventListener('submit', e => e.preventDefault(), {once: true});
                      document.querySelector('form[data-loading]').requestSubmit();
                    }""")
                    playwright.expect(dialog).to_be_visible()
                    page.keyboard.press("Escape")
                    playwright.expect(dialog).to_be_visible()
                    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))")
                    playwright.expect(dialog).not_to_be_visible()
                    assert page.locator("[aria-busy], [aria-disabled]").count() == 0

                    # Progressive enhancement: forms work without JavaScript.
                    plain = browser.new_page(java_script_enabled=False)
                    plain.goto(base)
                    plain.locator(".saved-open button").first.click()
                    plain.wait_for_url("**/schedule")
                    assert not errors, errors
                finally:
                    browser.close()
        finally:
            release.set()
            server.should_exit = True
            thread.join(timeout=10)
            sock.close()
            assert not thread.is_alive()
