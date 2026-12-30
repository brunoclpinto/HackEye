"""v26.6.0 Lab UI: the frame schedule is automatic (the fps box is empty = the phone's frames when the recording has a timings sidecar,
else 6 fps), runs name the schedule they used, and a noCut `unspoken` part shows greyed after the text.

The test recording has no timings sidecar, so the server's own auto-resolution is unit-tested (tests/test_lab_frame_times_auto.py); here the
browser's request body and the run list / review rows are checked, with canned answers (page.route); nothing is written to the Lab."""
import json

from conftest import LONG_REC, open_lab
from test_lab import _session_run  # noqa: F401  (the session-analysed run, autouse)
import test_lab


def _capture_runs_post(page):
    posted = []

    def handle(route):
        if route.request.method == "POST":
            posted.append(route.request.post_data_json)
            route.fulfill(status=409, json={"detail": "e2e: not started"})   # the page treats it like "already running" and goes on
        else:
            route.continue_()
    page.route("**/api/runs", handle)
    return posted


def test_fps_box_is_empty_and_auto_sends_no_fps(page):
    posted = _capture_runs_post(page)
    open_lab(page, LONG_REC)
    assert page.input_value("#fpsInput") == ""
    assert page.get_attribute("#fpsInput", "placeholder") == "auto (phone frames / 5)"
    page.click("#analyseBtn")
    page.wait_for_function("() => !document.querySelector('#analyseBtn').disabled")
    assert len(posted) == 1 and "fps" not in posted[0] and "frameTimes" not in posted[0], posted
    page.fill("#fpsInput", "3")
    page.click("#analyseBtn")
    page.wait_for_function("() => !document.querySelector('#analyseBtn').disabled")
    assert len(posted) == 2 and posted[1]["fps"] == 3, posted
    assert not page.errors, page.errors


def test_run_list_names_the_schedule_a_run_used(page):
    run = test_lab.FULL_RUN

    def handle(route):
        resp = route.fetch()
        runs = resp.json()
        for r in runs:
            if r["id"] == run:
                r["request"] = {**r["request"], "frameTimes": [0.1, 0.5], "frameTimesFrom": f"{LONG_REC}.timings.jsonl", "fps": 2.5}
        route.fulfill(response=resp, json=runs)
    page.route(f"**/api/runs?recording={LONG_REC}", handle)
    open_lab(page, LONG_REC, run=run)
    page.wait_for_selector("#runList li")
    assert "phone frames (2.5 fps)" in page.inner_text("#runList")
    assert not page.errors, page.errors


def test_unspoken_part_is_greyed_after_the_text_in_review_rows(page):
    run = test_lab.FULL_RUN
    seen = {}

    def handle(route):
        resp = route.fetch()
        doc = resp.json()
        sp = next(e for e in doc["events"] if e["type"] == "speech")
        sp["unspoken"], sp["merged"] = "then a curb at 1", True
        seen["text"] = sp["text"]
        route.fulfill(response=resp, json=doc)
    page.route(f"**/api/runs/{run}/events.json*", handle)
    open_lab(page, LONG_REC, run=run)
    page.wait_for_selector("#rvList .rv-row")
    # the real causal run can carry `unspoken` parts of its own: look at the injected one only
    span = page.locator("#rvList .rv-text .unspoken", has_text="then a curb at 1")
    span.first.wait_for()
    assert span.count() == 1 and span.first.inner_text().strip() == "then a curb at 1"
    assert span.first.get_attribute("title") == "not spoken (noCut)"
    color = span.first.evaluate("e => getComputedStyle(e).color")
    assert color != page.locator("#rvList .rv-text").first.evaluate("e => getComputedStyle(e).color")
    assert json.dumps(seen["text"]) in json.dumps(page.locator("#rvList .rv-text").first.inner_text()) or seen["text"] in page.inner_text("#rvList")
    assert not page.errors, page.errors
