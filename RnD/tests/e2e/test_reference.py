"""Reference section (v26.4.0): the offline reference of a run. The back end is mocked with Playwright routes (no GPU, no job):
the section is visible for a done run, Build is gated, a reference.json fixture renders as three tables and the PNG, the job
progress / Cancel / error paths work, and polling stops once the job is done."""

import base64
import json
import re

import test_lab
from conftest import BASE, api, open_lab
from test_lab import (
    _session_run,  # noqa: F401  (the session-analysed run; autouse here too so -k reference works alone)
)

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
BUILT = "2026-11-28T10:00:00Z"
DONE = {
    "status": "done",
    "progress": 1.0,
    "error": None,
    "version": "v26.4.0",
    "builtAt": BUILT,
    "settings": {},
    "timings": {"totalS": 41.5},
    "metrics": {
        "pose": {
            "pathM": 123.4,
            "durationS": 75,
            "gpsRatio": None,
            "labVsRef": {"transErrM": 1.5, "headingErrDeg": 4.2, "speedRatio": 1.1, "segments": 9},
            "refVsGyro": None,
        },
        "map": {
            "bands": [
                {
                    "band": "0-5",
                    "objPrecision": 0.5,
                    "objRecall": 0.25,
                    "objIoU": 0.2,
                    "surfaceAgree": 0.9,
                    "labUnknownShare": 0.1,
                    "cells": 800,
                },
                {
                    "band": "5-10",
                    "objPrecision": None,
                    "objRecall": None,
                    "objIoU": None,
                    "surfaceAgree": None,
                    "labUnknownShare": None,
                    "cells": 0,
                },
            ]
        },
        "depth": {"bands": [{"band": "0-5", "absRelMedian": 0.12, "absRelP90": 0.4, "count": 1000}]},
    },
}


class Mock:
    """The reference API of one run: `doc` is what GET returns (None = 404), `gets` counts the GETs, POST starts a running job."""

    def __init__(self, doc=None, post_status=202, post_detail=None):
        self.doc, self.gets, self.posts, self.deletes = doc, 0, 0, 0
        self.post_status, self.post_detail = post_status, post_detail

    def handle(self, route):
        req = route.request
        if req.method == "GET":
            self.gets += 1
            if self.doc is None:
                return route.fulfill(
                    status=404, content_type="application/json", body=json.dumps({"status": "missing"})
                )
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(self.doc))
        if req.method == "POST":
            self.posts += 1
            if self.post_status != 202:
                return route.fulfill(
                    status=self.post_status,
                    content_type="application/json",
                    body=json.dumps({"detail": self.post_detail}),
                )
            self.doc = {"status": "running", "progress": 0.4}
            return route.fulfill(status=202, content_type="application/json", body=json.dumps({"status": "running"}))
        self.deletes += 1
        self.doc = {"status": "cancelled", "progress": 0.4}
        return route.fulfill(status=200, content_type="application/json", body="{}")


def _open(page, mock):
    run = test_lab.FULL_RUN
    page.route(re.compile(r"/api/runs/[^/]+/reference(/job)?(\?.*)?$"), mock.handle)
    page.route(
        re.compile(r"/api/runs/[^/]+/reference/png"),
        lambda r: r.fulfill(status=200, content_type="image/png", body=PNG),
    )
    rec = api(f"/api/runs/{run}")["request"]["recording"]
    open_lab(page, rec, t=1, run=run)
    page.wait_for_function("() => document.querySelector('#runBadge').textContent.includes('run ')")
    page.evaluate("document.querySelector('#secReference').open = true")


def test_section_visible_and_build_enabled_for_done_run(page):
    mock = Mock()
    _open(page, mock)
    assert page.is_visible("#secReference")
    page.wait_for_function("() => !document.querySelector('#refBuild').disabled")
    assert page.inner_text("#refBuild") == "Build reference"
    assert page.is_hidden("#refCancel") and page.is_hidden("#refProgress")
    assert "No reference" in page.inner_text("#refMsg")
    assert not page.errors, page.errors


def test_build_disabled_without_a_run(page):
    mock = Mock()
    page.route(re.compile(r"/api/runs/[^/]+/reference"), mock.handle)
    page.goto(BASE)
    page.wait_for_selector("#secReference")
    page.evaluate("document.querySelector('#secReference').open = true")  # a closed <details> has no innerText
    assert page.is_disabled("#refBuild")
    assert "Open a finished run" in page.inner_text("#refMsg")


def test_done_reference_renders_tables_and_png(page):
    mock = Mock(DONE)
    _open(page, mock)
    page.wait_for_selector("#refOut .ref-map")
    pose = page.inner_text("#refOut .ref-pose")
    assert "123.4 m" in pose and "1:15" in pose and "1.50 m" in pose and "–" in pose  # gpsRatio / refVsGyro null -> "–"
    rows = page.eval_on_selector_all(
        "#refOut .ref-map tbody tr", "(trs) => trs.map(tr => [...tr.cells].map(c => c.textContent))"
    )
    assert rows[0] == ["0-5 m", "50.0%", "25.0%", "20.0%", "90.0%", "10.0%", "800"]
    assert rows[1][1:5] == ["–", "–", "–", "–"]
    drows = page.eval_on_selector_all(
        "#refOut .ref-depth tbody tr", "(trs) => trs.map(tr => [...tr.cells].map(c => c.textContent))"
    )
    assert drows == [["0-5 m", "0.120", "0.400", "1000"]]
    img = page.get_attribute("#refOut .ref-png", "href")
    assert img == f"/api/runs/{test_lab.FULL_RUN}/reference/png?v={BUILT.replace(':', '%3A')}"
    assert page.get_attribute("#refOut .ref-png", "target") == "_blank"
    page.wait_for_function(
        "() => { const i = document.querySelector('#refOut .ref-png img'); return i && i.complete && i.naturalWidth > 0; }"
    )
    assert page.inner_text("#refBuild") == "Build again"
    assert not page.errors, page.errors


def test_build_progress_cancel(page):
    mock = Mock()
    _open(page, mock)
    page.wait_for_function("() => !document.querySelector('#refBuild').disabled")
    page.click("#refBuild")
    page.wait_for_selector("#refProgress:visible")
    assert mock.posts == 1 and page.is_disabled("#refBuild") and page.is_visible("#refCancel")
    n = mock.gets
    page.wait_for_timeout(4500)
    assert mock.gets >= n + 2, "polls every 2 s while running"
    page.click("#refCancel")
    page.wait_for_function("() => document.querySelector('#refCancel').hidden")
    assert mock.deletes == 1
    assert "Cancelled" in page.inner_text("#refMsg") and not page.is_disabled("#refBuild")


def test_polling_stops_when_done(page):
    mock = Mock()
    _open(page, mock)
    page.wait_for_function("() => !document.querySelector('#refBuild').disabled")
    page.click("#refBuild")
    page.wait_for_selector("#refProgress:visible")
    mock.doc = DONE
    page.wait_for_selector("#refOut .ref-pose", timeout=10_000)
    n = mock.gets
    page.wait_for_timeout(4500)
    assert mock.gets == n, "no polling once the reference is done"


def test_error_shows_message_and_build_again(page):
    mock = Mock({"status": "error", "progress": 0.3, "error": "DA3 out of memory"})
    _open(page, mock)
    page.wait_for_function("() => document.querySelector('#refMsg').textContent.includes('DA3 out of memory')")
    assert page.inner_text("#refBuild") == "Build again" and not page.is_disabled("#refBuild")
    assert page.query_selector("#refOut .ref-pose") is None


def test_build_conflict_toasts_detail(page):
    mock = Mock(post_status=409, post_detail="a collision run is running")
    _open(page, mock)
    page.wait_for_function("() => !document.querySelector('#refBuild').disabled")
    page.click("#refBuild")
    page.wait_for_function("() => document.body.textContent.includes('a collision run is running')")
    assert not page.is_disabled("#refBuild")
