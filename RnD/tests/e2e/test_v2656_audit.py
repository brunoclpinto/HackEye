"""v26.5.6 Lab UI: the audit labels in the review list (badge, filter) and GET /api/runs/<id>/collisions/<cid>/audit.
The badge / filter test fulfils the audit request from the page (so it needs only the static files); the API test needs the server code of v26.5.6
(restart the Lab first)."""
import json

from conftest import LONG_REC, api, open_lab
from test_lab import _session_run  # noqa: F401  (the session-analysed run, autouse)
import test_lab


def _run():
    return test_lab.FULL_RUN


def _cid():
    """The collision run the Lab loads by default: the last finished one (collisions.js pickCollision); earlier tests / older code
    may have left others, whose events (e.g. merged phrases) need not match."""
    done = [c for c in api(f"/api/runs/{_run()}/collisions") if (c.get("status") or "done") == "done"]
    return done[-1]["id"]


def _fake_audit(lidar):
    """Label the run's events: the 1st speech phantom, the 2nd wrong, the rest real; beeps surface."""
    rows, n = [], 0
    for e in api(f"/api/runs/{_run()}/events.json?collision={_cid()}")["events"]:
        if e["type"] == "speech" and e.get("text"):
            cls = ("phantom", "wrong")[n] if n < 2 else "real"
            n += 1
            rows.append({"type": "speech", "t": round(e["t"], 3), "text": e["text"], "cls": cls, "basis": "lidar" if lidar else "track"})
        elif e["type"] == "beeps":
            rows.append({"type": "beeps", "t": round(e["t"], 3), "text": e.get("text", ""), "cls": "surface"})
    return {"version": 1, "collision": _cid(), "lidar": lidar, "rows": rows,
            "speech": {"total": n, "phantom": 1, "wrong": min(1, n - 1), "real": max(0, n - 2)}, "beeps": {"total": len(rows) - n, "surface": len(rows) - n}}, n


def _open_with_audit(page, lidar):
    doc, n = _fake_audit(lidar)
    page.route("**/collisions/*/audit", lambda route: route.fulfill(json=doc))
    open_lab(page, LONG_REC, run=_run(), t=1)
    page.wait_for_function("() => document.querySelectorAll('#rvList .rv-row').length > 0")
    return doc, n


def test_audit_badges_and_the_suspect_filter(page):
    doc, n = _open_with_audit(page, True)
    k = min(n, 2)                                          # suspect rows: the first phrase is phantom, the second (when there is one) wrong
    assert page.locator("#rvAuditFilter").is_hidden()
    page.click("#rvAuditBtn")
    page.wait_for_function("() => document.querySelectorAll('#rvList .rv-audit-badge').length > 0")
    assert page.locator("#rvList .rv-audit-badge").count() == len(doc["rows"])
    assert page.locator("#rvList .rv-audit-badge.phantom").count() == 1
    assert "phantom" in page.inner_text("#rvAuditSum")
    page.select_option("#rvAuditFilter", "suspect")
    page.wait_for_function("() => document.querySelectorAll('#rvList .rv-row').length === " + str(k))
    assert {r.get_attribute("data-audit") for r in page.locator("#rvList .rv-row").all()} == set(["phantom", "wrong"][:k])
    page.select_option("#rvAuditFilter", "real")
    page.wait_for_function("(n) => document.querySelectorAll('#rvList .rv-row').length === n", arg=n - k)
    # a click on the time of a listed event seeks to it, as before
    page.select_option("#rvAuditFilter", "suspect")
    page.wait_for_function("(k) => document.querySelectorAll('#rvList .rv-row').length === k", arg=k)
    t = [e["t"] for e in api(f"/api/runs/{_run()}/events.json?collision={_cid()}")["events"] if e["type"] == "speech"][k - 1]
    page.locator("#rvList .rv-row .rv-time").nth(k - 1).click()
    page.wait_for_function("(t) => Math.abs(document.querySelector('#video').currentTime - t) < 0.3", arg=t)
    page.click("#rvAuditBtn")                              # second click hides the labels
    page.wait_for_function("() => document.querySelectorAll('#rvList .rv-audit-badge').length === 0")
    assert page.locator("#rvAuditFilter").is_hidden()
    assert not page.errors, page.errors


def test_audit_badge_says_when_there_is_no_lidar(page):
    _open_with_audit(page, False)
    page.click("#rvAuditBtn")
    page.wait_for_function("() => document.querySelectorAll('#rvList .rv-audit-badge').length > 0")
    assert "no LiDAR" in page.locator("#rvList .rv-audit-badge.phantom").first.inner_text()
    assert "no LiDAR" in page.inner_text("#rvAuditSum")
    assert not page.errors, page.errors


def test_audit_endpoint_labels_every_event_and_is_cached():
    cid = _cid()
    doc = api(f"/api/runs/{_run()}/collisions/{cid}/audit")
    ev = api(f"/api/runs/{_run()}/events.json?collision={cid}")["events"]
    want = sum(1 for e in ev if (e["type"] == "speech" and e.get("text")) or e["type"] == "beeps")
    assert len(doc["rows"]) == want and doc["collision"] == cid
    assert isinstance(doc["lidar"], bool)
    assert {r["cls"] for r in doc["rows"]} <= {"real", "wrong", "phantom", "beside", "unknown", "surface"}
    assert doc["speech"]["total"] == sum(1 for r in doc["rows"] if r["type"] == "speech")
    assert json.dumps(api(f"/api/runs/{_run()}/collisions/{cid}/audit")) == json.dumps(doc)
