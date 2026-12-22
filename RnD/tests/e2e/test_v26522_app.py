"""v26.5.22 (HKA26.2 L2) Lab UI: the "App vs Lab (live)" and "Cost (app timings)" panels.

The test recording has no app sidecars, so the browser is handed a recording list that names them and canned answers for the
new endpoints (page.route); nothing is written to the Lab. The compare test needs the session run (test_lab)."""
from conftest import LONG_REC, open_lab, now
from test_lab import _session_run  # noqa: F401  (the session-analysed run, autouse)
import test_lab

LIVE = f"/media/{LONG_REC}/{LONG_REC}.live.jsonl"
TIMINGS = f"/media/{LONG_REC}/{LONG_REC}.timings.jsonl"


def _app(a, **kw):
    return {"type": "speech", "text": "x", "latencyS": 0.2, **a, **kw}


COMPARE = {
    "recording": LONG_REC, "run": "r", "collision": "c1", "a": "app", "b": "c1", "window": [0.0, 120.0],
    "events": {
        "same": 7,
        "changed": [{"t": 12.0, "type": "speech", "a": _app({"t": 12.0, "text": "Pole ahead", "role": "danger"}),
                     "b": {"t": 12.2, "type": "speech", "text": "Pole at 12 o'clock"}}],
        "onlyA": [_app({"t": 20.5, "text": "Stairs"}), {"t": 31.0, "type": "beeps", "text": "pole", "kind": "collision-center", "clock": 12}],
        "onlyB": [{"t": 40.0, "type": "speech", "text": "Lab only"}],
    },
    "summary": {"app": 10, "lab": 9, "same": 7, "changed": 1, "onlyApp": 2, "onlyLab": 1, "outsideRun": 3, "medianLatencyS": 0.21},
    "latency": {"count": 8, "medianS": 0.21, "p90S": 0.4, "maxS": 0.5},
}

COST = {
    "recording": LONG_REC, "firstFrameHostT": 1000.0,
    "header": {"spec": "hackeye-timings/1", "device": "iPhone13,4", "os": "27.2.1", "scheduler": "free"},
    "end": None, "truncated": False, "frames": 120, "spanS": 59.5,
    "stages": [{"stage": n, "count": 120, "p50": p50, "p90": p90, "mean": mean, "max": mx}
               for n, p50, p90, mean, mx in (("seg", 31.0, 34.2, 31.5, 40.0), ("depth", 5.6, 6.0, 5.7, 7.0), ("audio", 0.0, 0.1, 0.02, 0.4))],
    "total": {"count": 120, "p50": 47.1, "p90": 55.0, "mean": 48.0, "max": 70.0},
    "queue": {"count": 120, "p50": 1.2, "p90": 2.0, "mean": 1.4, "max": 3.0},
    "top": [{"stage": "seg", "mean": 31.5}, {"stage": "depth", "mean": 5.7}, {"stage": "audio", "mean": 0.02}],
    "motion": None,
    "fps": {"overall": 2.0, "binS": 1.0, "bins": [{"t": float(i), "fps": float(1 + i % 3)} for i in range(60)]},
    "dropped": {"count": 480, "share": 0.8},
    "thermal": {"timeline": [{"t": 0.5, "state": "nominal"}, {"t": 40.0, "state": "fair"}], "counts": {"nominal": 80, "fair": 40}},
}


def _mock_library(page, live=True, timings=True):
    def handle(route):
        resp = route.fetch()
        recs = resp.json()
        for r in recs:
            if r["id"] == LONG_REC:
                r["live"], r["timings"] = (LIVE if live else None), (TIMINGS if timings else None)
        route.fulfill(response=resp, json=recs)
    page.route("**/api/recordings", handle)


def _mock_cost(page):
    page.route("**/api/recordings/*/timings", lambda route: route.fulfill(json=COST))


def test_panels_appear_only_for_a_recording_with_sidecars(page):
    open_lab(page, LONG_REC)
    assert page.locator("#secApp").is_hidden() and page.locator("#secCost").is_hidden()
    page2 = page.context.new_page()
    _mock_library(page2)
    page2.goto(page.url)
    page2.wait_for_selector("#secApp:not([hidden])")
    page2.click("#secApp > summary")  # the panel is a collapsed <details>
    assert page2.locator("#secCost").is_visible() and page2.locator("#appAnalyse").is_visible()
    assert "app live + timings" in page2.inner_text("#recList")
    page2.close()
    assert not page.errors, page.errors


def test_only_timings_shows_the_analyse_button_and_the_cost_but_no_compare(page):
    _mock_library(page, live=False)
    open_lab(page, LONG_REC)
    page.wait_for_selector("#secApp:not([hidden])")
    page.click("#secApp > summary")
    assert page.locator("#appAnalyse").is_visible()
    page.wait_for_function("() => document.querySelector('#appMsg').textContent.includes('no live sidecar')")  # set on the toggle event
    assert page.locator("#secCost").is_visible()


def test_cost_table_sparkline_and_thermal(page):
    _mock_library(page)
    _mock_cost(page)
    open_lab(page, LONG_REC)
    page.wait_for_selector("#secCost:not([hidden])")
    page.click("#secCost > summary")
    page.wait_for_selector("#costTable tr[data-stage='seg']")
    rows = page.locator("#costTable tbody tr")
    assert [r.get_attribute("data-stage") for r in rows.all()] == ["seg", "depth", "audio", "total", "queue"]
    assert [c.inner_text() for c in page.locator("#costTable tr[data-stage='seg'] td").all()] == ["seg", "31.0", "34.2", "31.5", "40.0"]
    assert "Top 3 by mean: seg 31.5" in page.inner_text("#costTop")
    assert "2.00 fps reached" in page.inner_text("#costSummary") and "80 %" in page.inner_text("#costSummary")
    assert page.locator("#costFps polyline").count() == 1
    assert "0:00 nominal" in page.inner_text("#costThermal") and "0:40 fair" in page.inner_text("#costThermal")
    spark = page.locator("#costFps")
    spark.scroll_into_view_if_needed()
    box = spark.bounding_box()
    spark.click(position={"x": box["width"] * 0.5, "y": box["height"] / 2})      # the middle of the 60 s span
    page.wait_for_function("() => Math.abs(document.querySelector('#video').currentTime - 29.5) < 1.5")
    assert not page.errors, page.errors


def test_compare_lists_click_to_seek_and_app_verdict_source(page):
    run = test_lab.FULL_RUN
    _mock_library(page)
    page.route(f"**/api/runs/{run}/collisions/*/compare-app", lambda route: route.fulfill(json=COMPARE))
    posted = []

    def reviews(route):
        if route.request.method == "POST":
            body = route.request.post_data_json
            posted.append(body)
            route.fulfill(status=201, json={"id": "e2eapp01", "kind": "verdict", "verdict": body["verdict"], "source": "app", "t": body["t"],
                                            "event": body["event"], "runId": run, "collisionId": body["collisionId"], "note": ""})
        else:
            route.continue_()
    page.route(f"**/api/recordings/{LONG_REC}/reviews", reviews)
    open_lab(page, LONG_REC, run=run)
    page.wait_for_selector("#secApp:not([hidden])")
    page.click("#secApp > summary")
    page.wait_for_selector("#appSummary")
    text = page.inner_text("#appSummary")
    assert "app 10 · Lab 9 · 7 the same · 1 changed · 2 only app · 1 only Lab" in text and "median audio latency 0.21 s" in text
    assert page.locator("#appChanged li").count() == 1 and page.locator("#appOnlyApp li").count() == 2
    assert page.locator("#appOnlyLab li").count() == 1 and "7 the same" in page.inner_text("#appSame")
    assert "Pole ahead" in page.inner_text("#appChanged") and "Pole at 12 o'clock" in page.inner_text("#appChanged")
    assert "3 app events lie outside" in page.inner_text("#appOut")
    page.locator("#appOnlyApp li", has_text="Stairs").locator(".app-seek").click()
    page.wait_for_function("() => Math.abs(document.querySelector('#video').currentTime - 20.5) < 0.6")
    assert abs(now(page) - 20.5) < 0.6
    page.locator("#appOnlyApp li", has_text="Stairs").locator(".app-v.incorrect").click()
    page.wait_for_function("(n) => document.querySelectorAll('#appOnlyApp .app-v[aria-pressed=true]').length === n", arg=1)
    assert len(posted) == 1 and posted[0]["source"] == "app" and posted[0]["verdict"] == "incorrect"
    assert posted[0]["event"]["text"] == "Stairs" and posted[0]["runId"] == run
    assert not page.locator("#appOnlyLab .app-v").count()                   # Lab-only rows are not the app's to judge
    assert not page.errors, page.errors


def test_analyse_app_frames_posts_a_frame_list_run(page):
    _mock_library(page)
    bodies = []

    def runs(route):
        if route.request.method == "POST":
            bodies.append(route.request.post_data_json)
            route.fulfill(status=422, json={"detail": "e2e: not really started"})
        else:
            route.continue_()
    page.route("**/api/runs", runs)
    open_lab(page, LONG_REC)
    page.wait_for_selector("#secApp:not([hidden])")
    page.click("#secApp > summary")
    page.click("#appAnalyse")
    page.wait_for_timeout(500)
    assert len(bodies) == 1
    b = bodies[0]
    assert b["recording"] == LONG_REC and b["frameTimesFrom"] == f"{LONG_REC}.timings.jsonl"
    assert "start" not in b and "end" not in b and "frameTimes" not in b and b["model"]
