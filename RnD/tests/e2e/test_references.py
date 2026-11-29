"""References section (v26.4.1): the reference library list, flags, review save. The API is mocked with Playwright routes
(the library holds no data on a staging Lab): rows with flags, the PNG on row click, Save sends the parsed ranges,
an invalid range shows an error without a request, a 422 detail is shown."""

import base64
import json
import re

from conftest import BASE

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _row(rec, gps=1.0, gait_ok=True, anchored=7, review=None):
    return {
        "recording": rec,
        "runId": "abc123abc123",
        "builtAt": "2026-11-28T10:00:00Z",
        "version": "v26.4.1",
        "range": [0, 120],
        "source": {"w": 1920, "h": 1080},
        "pose": {"pathM": 123.4, "durationS": 120, "gpsRatio": gps, "refVsGyroDeg": 3.2, "labSpeedRatio": 1.05},
        "gait": {
            "cadenceHz": 1.8, "walkingShare": 0.8, "stepM": 0.71, "expectedStepM": 0.75,
            "ratio": 0.95, "ok": gait_ok, "impliedCameraHeightM": 1.3,
        },
        "chain": {"anchored": anchored, "windows": 7},
        "flags": [f for f, on in (("gps", not 0.9 <= gps <= 1.1), ("gait", not gait_ok), ("anchor", anchored < 6)) if on],
        "review": review,
    }


class Mock:
    def __init__(self, rows, put_status=200, put_detail=None):
        self.rows, self.puts, self.put_status, self.put_detail = rows, [], put_status, put_detail

    def list(self, route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps(self.rows))

    def review(self, route):
        req = route.request
        if req.method != "PUT":
            return route.fulfill(status=404, content_type="application/json", body="{}")
        body = json.loads(req.post_data)
        self.puts.append((req.url, body))
        if self.put_status != 200:
            return route.fulfill(
                status=self.put_status, content_type="application/json", body=json.dumps({"detail": self.put_detail})
            )
        return route.fulfill(
            status=200, content_type="application/json", body=json.dumps({**body, "updatedAt": "2026-11-28T11:00:00Z"})
        )


def _open(page, mock):
    page.route(re.compile(r"/api/references(\?.*)?$"), mock.list)
    page.route(re.compile(r"/api/references/[^/]+/review$"), mock.review)
    page.route(
        re.compile(r"/api/references/[^/]+/png"), lambda r: r.fulfill(status=200, content_type="image/png", body=PNG)
    )
    page.goto(BASE)
    page.wait_for_selector("#secReferences")
    assert page.evaluate("!document.querySelector('#secReferences').open"), "collapsed by default"
    page.evaluate("document.querySelector('#secReferences').open = true")  # a closed <details> has no innerText
    page.wait_for_selector("#refsOut .refs-table tbody tr")


def test_section_rows_and_flags(page):
    mock = Mock([_row("Chest-0001"), _row("Head-0002", gps=0.88, gait_ok=False, anchored=3)])
    _open(page, mock)
    assert page.is_visible("#secReferences")
    cells = page.eval_on_selector_all(
        "#refsOut tbody tr", "(trs) => trs.map(tr => [...tr.cells].map(c => c.innerText.trim()))"
    )
    assert cells[0][:9] == ["Chest-0001", "1920×1080", "123 m", "1.00", "0.71 m (0.75)", "3.2°", "1.05", "7/7", ""]
    assert cells[1][0] == "Head-0002" and cells[1][7] == "3/7"
    assert page.eval_on_selector_all("#refsOut tbody tr:nth-child(1) .ref-flag", "(e) => e.map(x => x.textContent)") == []
    assert page.eval_on_selector_all("#refsOut tbody tr:nth-child(2) .ref-flag", "(e) => e.map(x => x.textContent)") == [
        "gps", "gait", "anchor",
    ]
    assert not page.errors, page.errors


def test_row_click_shows_png(page):
    _open(page, Mock([_row("Chest-0001"), _row("Head-0002")]))
    page.click("#refsOut tbody tr:nth-child(2) td")
    page.wait_for_selector("#refsPng img")
    assert page.get_attribute("#refsPng img", "src") == "/api/references/Head-0002/png?v=2026-11-28T10%3A00%3A00Z"
    page.wait_for_function("() => { const i = document.querySelector('#refsPng img'); return i.complete && i.naturalWidth > 0; }")


def test_save_review_sends_parsed_ranges(page):
    mock = Mock([_row("Chest-0001")])
    _open(page, mock)
    page.select_option("#refsOut .refs-verdict", "usable")
    page.fill("#refsOut .refs-ranges", "12-40, 300-320")
    page.fill("#refsOut .refs-note", "wobble")
    page.click("#refsOut .refs-save")
    page.wait_for_function("() => document.querySelector('.refs-status').textContent === 'Saved'")
    assert len(mock.puts) == 1
    url, body = mock.puts[0]
    assert url.endswith("/api/references/Chest-0001/review")
    assert body == {"verdict": "usable", "badRanges": [[12, 40], [300, 320]], "note": "wobble"}


def test_existing_review_prefills(page):
    rev = {"verdict": "bad", "badRanges": [[1, 2.5]], "note": "n", "updatedAt": "x"}
    _open(page, Mock([_row("Chest-0001", review=rev)]))
    assert page.input_value("#refsOut .refs-verdict") == "bad"
    assert page.input_value("#refsOut .refs-ranges") == "1-2.5"
    assert page.input_value("#refsOut .refs-note") == "n"


def test_invalid_range_errors_without_request(page):
    mock = Mock([_row("Chest-0001")])
    _open(page, mock)
    page.fill("#refsOut .refs-ranges", "40-12")
    page.click("#refsOut .refs-save")
    page.wait_for_function("() => document.querySelector('.refs-status').textContent.includes('start must be less')")
    assert mock.puts == []


def test_server_422_detail_is_shown(page):
    mock = Mock([_row("Chest-0001")], put_status=422, put_detail="range 500-600 is outside the reference range")
    _open(page, mock)
    page.fill("#refsOut .refs-ranges", "500-600")
    page.click("#refsOut .refs-save")
    page.wait_for_function("() => document.querySelector('.refs-status').textContent.includes('outside the reference range')")
    assert len(mock.puts) == 1
    assert "err" in page.get_attribute(".refs-status", "class")
