"""Isolated browser regression for manual processing over HTTP LAN and localhost."""
import json
import mimetypes
import os
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist"
WORK = "sonarr:85"


def item(number):
    state = "already-enhanced" if number in (1, 2) else "english-missing" if number == 6 else "ready"
    subtitles = [{"language": "ar", "valid": True}, {"language": "en", "valid": number != 6}]
    file = {"id": f"sonarr:file:{number}", "state": state, "pair": None, "subtitles": subtitles, "choices": {}}
    if number == 4:
        file.update(job_state="blocked-prerequisites", job_error="source_file_inaccessible")
    return {"id": f"sonarr:item:{number}", "work_id": WORK, "season": 2, "state": state,
            "metadata": {"episodeNumber": number}, "monitored": True, "effective_monitored": True,
            "files": [file]}


def verify(browser, origin, language, secure):
    labels = json.loads((ROOT / f"src/locales/{language}.json").read_text(encoding="utf-8"))
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.add_init_script(f"localStorage.setItem('script-interface-language', '{language}')")
    requests = []
    disabled = True

    def mock(route):
        url = urlsplit(route.request.url)
        assert f"{url.scheme}://{url.netloc}" == origin, "Unexpected network request"
        if not url.path.startswith("/api/v1/"):
            file = DIST / (url.path.lstrip("/") or "index.html")
            assert file.is_file(), url.path
            route.fulfill(path=file, content_type=mimetypes.guess_type(file)[0] or "application/octet-stream")
            return
        path = url.path.removeprefix("/api/v1")
        if path == "/automation/admit":
            request = route.request.post_data_json
            assert route.request.method == "POST"
            assert route.request.header_value("x-script-request") == "1"
            assert route.request.header_value("origin") == origin
            request_id = uuid.UUID(request["request_id"])
            assert request_id.version == 4 and str(request_id) == request["request_id"]
            requests.append(request)
            if disabled:
                route.fulfill(status=403, json={"error": {"code": "inference_disabled", "parameters": {}}})
                return
            ids = request["item_ids"] if request["kind"] == "episode" else [f"sonarr:item:{n}" for n in range(3,14) if n != 6]
            route.fulfill(status=202, json={"request_id": request["request_id"], "accepted": [{"item_ids": [i], "job_id": "mock-" + i} for i in ids], "skipped": [], "blocked": []})
            return
        responses = {
            "/auth/status": {"initialized": True, "setup_available": False},
            "/auth/session": {"authenticated": True, "role": "owner"},
            "/automation/status": {"mode": "manual", "queue_active": 0, "queue_waiting": 0},
            "/version": {"version": "1.2.0", "update_available": False},
            f"/library/works/{WORK}": {"id": WORK, "available": True, "metadata": {"title": "The Sopranos", "monitored": True}, "summary": {"total": 13, "ready": 10, "remaining": 11, "enhanced": 2, "missing": 1}},
            f"/library/works/{WORK}/seasons": [{"season": 2, "items": 13, "ready": 10, "monitored_incomplete": 11, "monitored": True, "effective_monitored": True}],
            f"/library/works/{WORK}/items": [item(n) for n in range(1,14)],
        }
        # URLSearchParams may percent-encode the work ID.
        from urllib.parse import unquote
        route.fulfill(json=responses[unquote(path)])

    page.route("**/*", mock)
    page.goto(origin + "/#/series/sonarr%3A85")
    assert page.evaluate("isSecureContext") is secure
    if not secure:
        assert page.evaluate("typeof crypto.randomUUID") == "undefined"
    episode = page.get_by_role("row").filter(has_text="S02E03").get_by_role("button", name=labels["Process"], exact=True)
    season = page.get_by_role("button", name=labels["Process remaining"], exact=True).last
    expect(episode).to_be_enabled()
    expect(page.get_by_role("row").filter(has_text="S02E04").get_by_text(labels["source_file_inaccessible"], exact=True)).to_be_visible()
    expect(page.get_by_role("row").filter(has_text="S02E06").get_by_role("button", name=labels["Process"], exact=True)).to_have_count(0)
    episode.click()
    expect(page.get_by_role("alert").filter(has_text=labels["inference_disabled"])).to_be_visible()
    expect(episode).to_be_enabled()
    assert requests[-1]["kind"] == "episode" and requests[-1]["item_ids"] == ["sonarr:item:3"]
    first = requests[-1]["request_id"]
    disabled = False
    episode.click()
    expect(page.get_by_text(labels["Processing request recorded"], exact=True)).to_be_visible()
    assert requests[-1]["request_id"] == first
    expect(season).to_be_enabled()
    season.click()
    expect(season).to_be_enabled()
    assert requests[-1]["kind"] == "season" and requests[-1]["season"] == 2 and requests[-1]["work_ids"] == [WORK]
    assert requests[-1]["request_id"] != first
    assert len(requests) == 3
    page.evaluate("""() => {
        const original = Storage.prototype.setItem;
        Storage.prototype.setItem = function(key, value) {
            if (key.startsWith('script-direct:')) throw new Error('synthetic client failure');
            return original.call(this, key, value);
        };
    }""")
    episode.click()
    expect(page.get_by_role("alert").filter(has_text=labels["client_action_failed"])).to_be_visible()
    assert len(requests) == 3
    page.close()
    print(f"PASS {origin} ({language}): valid UUID, individual retry, season request, localized errors")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        executable = os.environ.get("SCRIPT_TEST_CHROMIUM")
        browser = playwright.chromium.launch(headless=True, **({"executable_path": executable} if executable else {}))
        try:
            verify(browser, "http://localhost:15151", "en", True)
            verify(browser, "http://192.168.1.10:15151", "en", False)
            verify(browser, "http://192.168.1.10:15151", "ar", False)
        finally:
            browser.close()
