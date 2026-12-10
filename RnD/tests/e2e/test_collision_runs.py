"""Collision runs (v26.2.8, CONTRACTS 8 / 9 / 10): every re-run makes its own id (c1, c2, ...), kept side by side, selectable, compared A / B,
with reviews per collision run. They work on the session's own analysed run and delete the collision runs they make."""
import pytest
from conftest import annotations, api, collision_job, open_lab, seek
from test_lab import _session_run  # noqa: F401  (the session-analysed run; autouse here too so -k collision works alone)
import test_lab

OVERRIDE = '{"collision": {"speech.globalMinGapSeconds": 30}}'     # far fewer speech events than the default 2.5 s
GROUP = "#runList li.run-group"
ROWS = '#rvList .rv-row[data-rk^="ev:"]:not(.beeps)'


def _run():
    return test_lab.FULL_RUN


def _ids():
    return [c["id"] for c in api(f"/api/runs/{_run()}/collisions")]


def _drop(ids):
    for cid in ids:
        try:
            api(f"/api/runs/{_run()}/collisions/{cid}", "DELETE")
        except AssertionError:
            pass


def _row(cid):
    """The collision's row inside its run's group in the runs list (v26.2.10)."""
    return f'{GROUP}[data-run="{_run()}"] .coll-row[data-cid="{cid}"]'


def _wait_selected(page, cid):
    page.wait_for_function("(c) => document.querySelector(`#runList .coll-row.sel[data-cid=\"${c}\"]`) && document.querySelector('#runBadge').textContent.includes(c)",
                           arg=cid, timeout=120_000)
    page.wait_for_function("() => document.querySelectorAll('#rvList .rv-row').length > 0", timeout=20_000)


def _rerun(page, overrides=""):
    seq = api(f"/api/runs/{_run()}")["collisionSeq"]
    page.fill("#collOverrides", overrides)
    page.click("#rerunBtn")
    _wait_selected(page, f"c{seq + 1}")
    page.wait_for_function("() => !document.querySelector('#rerunBtn').disabled", timeout=120_000)
    return f"c{seq + 1}"


def test_rerun_makes_new_ids_switching_reloads_label_and_compare(page):
    made = []
    try:
        open_lab(page, test_lab.LONG_REC, run=_run(), t=5)
        page.wait_for_selector(f"{GROUP}[data-run='{_run()}'] .coll-row")
        n0 = len(_ids())
        assert page.locator(f"{GROUP}[data-run='{_run()}'] .coll-row.sel").get_attribute("data-cid") == _ids()[-1]
        a = _rerun(page, OVERRIDE); made.append(a)
        b = _rerun(page)           # identical settings still make a new id
        made.append(b)
        assert page.locator(f"{GROUP}[data-run='{_run()}'] .coll-row").count() == n0 + 2
        assert page.locator(f"{GROUP}[data-run='{_run()}'] .coll-row.sel").get_attribute("data-cid") == b
        assert "globalMinGapSeconds 30" in page.inner_text(_row(a))
        assert api(f"/api/runs/{_run()}/collisions")[-2]["overrides"] == {"collision": {"speech.globalMinGapSeconds": 30}}

        # switching reloads the events: the overridden run speaks less
        n_b = page.locator(ROWS).count()
        page.click(f"{_row(a)} .sub")
        _wait_selected(page, a)
        n_a = page.locator(ROWS).count()
        assert 0 < n_a < n_b, (n_a, n_b)

        # label: saved on change
        page.fill(f"{_row(a)} .coll-label", "e2e gap 30")
        page.press(f"{_row(a)} .coll-label", "Enter")
        page.wait_for_function("(c) => document.querySelector(`#cmpA option[value=\"${c}\"]`).textContent.includes('e2e gap 30')", arg=a)
        assert [c for c in api(f"/api/runs/{_run()}/collisions") if c["id"] == a][0]["label"] == "e2e gap 30"

        # the choice is kept per run
        open_lab(page, test_lab.LONG_REC, run=_run(), t=5)
        _wait_selected(page, a)

        # compare: the overrides key is in the settings table, rows seek the video
        page.click("#secCompare > summary")
        page.select_option("#cmpA", b)
        page.select_option("#cmpB", a)
        page.wait_for_selector("#cmpSettings")
        assert page.locator('#cmpSettings tr[data-key="overrides.collision.speech.globalMinGapSeconds"]').count() == 1
        page.evaluate("document.querySelector('#cmpOnlyA').open = true")
        row = page.locator("#cmpOnlyA button").first                     # in the default run, dropped by the 30 s gap
        row.wait_for()
        t = float(api(f"/api/runs/{_run()}/collisions/compare?a={b}&b={a}")["events"]["onlyA"][0]["t"])
        row.click()
        page.wait_for_function("(t) => Math.abs(document.querySelector('#video').currentTime - t) < 1.0", arg=t, timeout=10_000)
        assert not page.errors, page.errors
    finally:
        _drop(made)


def test_a_verdict_belongs_to_its_collision_run_and_a_reviewed_one_cannot_be_deleted(page, created_reviews):
    made = []
    try:
        made.append(collision_job(_run())["id"])
        made.append(collision_job(_run())["id"])
        a, b = made
        open_lab(page, test_lab.LONG_REC, run=_run(), t=5)
        page.click(f"{_row(a)} .sub")
        _wait_selected(page, a)
        row = page.locator(ROWS).first
        row.locator("button.rv-v.correct").click()
        page.wait_for_function("() => document.querySelector('#rvCorrect').textContent === '1'")
        page.wait_for_timeout(800)                                       # the POST is queued behind the optimistic update
        mine = [x for x in annotations(test_lab.LONG_REC) if x.get("collisionId") == a and x["kind"] == "verdict"]
        assert mine, annotations(test_lab.LONG_REC)
        created_reviews.append((test_lab.LONG_REC, mine[0]["id"]))
        assert mine[0]["runId"] == _run()

        page.click(f"{_row(b)} .sub")                                    # not shown on the other collision run
        _wait_selected(page, b)
        assert page.inner_text("#rvCorrect") == "0"
        page.click(f"{_row(a)} .sub")
        _wait_selected(page, a)
        assert page.inner_text("#rvCorrect") == "1"

        # v26.5.8 follow-up: a reviewed run asks a second time, naming the count; declining keeps it
        msgs = []

        def answer(d):
            msgs.append(d.message)
            if len(msgs) == 1:
                d.accept()
            else:
                d.dismiss()

        page.on("dialog", answer)
        page.click(f"{_row(a)} .coll-del")
        page.wait_for_timeout(1_500)
        page.remove_listener("dialog", answer)
        assert len(msgs) == 2 and "1 review" in msgs[1], msgs
        assert a in _ids()
    finally:
        for rec, ann_id in list(created_reviews):
            try:
                api(f"/api/recordings/{rec}/reviews/{ann_id}", "DELETE")
            except AssertionError:
                pass
        created_reviews.clear()
        _drop(made)


def test_bad_overrides_show_a_message_and_make_no_collision_run(page):
    open_lab(page, test_lab.LONG_REC, run=_run(), t=5)
    page.wait_for_selector(f"{GROUP}[data-run='{_run()}'] .coll-row")
    before = _ids()
    page.fill("#collOverrides", "{not json")
    page.click("#rerunBtn")
    page.wait_for_selector("#collOvErr:visible")
    assert "JSON" in page.inner_text("#collOvErr")
    page.fill("#collOverrides", '{"collision": {"distance.nope": "off"}}')
    page.click("#rerunBtn")
    page.wait_for_function("() => document.querySelector('#collOvErr').textContent.includes('distance.nope')", timeout=20_000)
    assert _ids() == before
    page.fill("#collOverrides", "")


def test_collision_run_ui_fits_a_phone(page):
    page.set_viewport_size({"width": 390, "height": 844})
    open_lab(page, test_lab.LONG_REC, run=_run(), t=5)
    page.evaluate("document.querySelector('#secRuns').open = true; document.querySelector('#secCompare').open = true")   # collapsed on a phone
    page.wait_for_selector(f"{GROUP}[data-run='{_run()}'] .coll-row")
    for sel in (f"{GROUP}[data-run='{_run()}']", f"{GROUP} .coll-row .coll-label", f"{GROUP} .coll-row .coll-del", "#collOverrides"):
        box = page.evaluate("(s) => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.right]; }", sel)
        assert box[0] >= 0 and box[1] <= 390 + 1, (sel, box)
    sw, iw = page.evaluate("[document.documentElement.scrollWidth, innerWidth]")
    assert sw <= iw, f"horizontal overflow: scrollWidth {sw} > innerWidth {iw}"


def test_rerun_shows_progress_and_cancel_in_its_row_and_cancel_leaves_nothing(page):
    """v26.2.10: the re-run is a job: a row in the run's group with the Analyse-style progress bar + Cancel; Cancel removes it, the id is burnt."""
    made = []
    try:
        open_lab(page, test_lab.LONG_REC, run=_run(), t=5)
        page.wait_for_selector(f"{GROUP}[data-run='{_run()}'] .coll-row")
        before = _ids()
        seq = api(f"/api/runs/{_run()}")["collisionSeq"]
        page.click("#rerunBtn")
        row = f"{GROUP}[data-run='{_run()}'] .coll-row[data-cid='c{seq + 1}']"
        page.wait_for_selector(f"{row} .progress", timeout=20_000)
        assert page.is_visible(f"{row} .coll-cancel") and page.is_disabled("#rerunBtn")
        assert page.inner_text(f"{row} .tag") == "running"
        page.wait_for_function("(r) => parseFloat(document.querySelector(r + ' .progress > div').style.width) > 0", arg=row, timeout=60_000)
        page.click(f"{row} .coll-cancel")
        page.wait_for_selector(row, state="detached", timeout=30_000)
        page.wait_for_function("() => !document.querySelector('#rerunBtn').disabled", timeout=30_000)
        assert _ids() == before
        assert api(f"/api/runs/{_run()}")["collisionSeq"] == seq + 1            # c<seq+1> is burnt
        made.append(collision_job(_run())["id"])
        assert made[0] == f"c{seq + 2}"
        assert not page.errors, page.errors
    finally:
        _drop(made)


def test_rerun_ends_in_a_row_of_its_runs_group_with_label_and_delete(page):
    made = []
    try:
        open_lab(page, test_lab.LONG_REC, run=_run(), t=5)
        page.wait_for_selector(f"{GROUP}[data-run='{_run()}'] .coll-row")
        a = _rerun(page)
        made.append(a)
        row = _row(a)
        assert page.locator(f"{GROUP}[data-run='{_run()}'] ul.coll-rows > li.coll-row[data-cid='{a}']").count() == 1      # inside its run's group
        assert page.inner_text(f"{row} .tag") == "done" and "speech" in page.inner_text(row) and "beeps" in page.inner_text(row)
        page.fill(f"{row} .coll-label", "e2e row label")
        page.press(f"{row} .coll-label", "Enter")
        for _ in range(50):                                              # the PATCH is async
            if [c for c in api(f"/api/runs/{_run()}/collisions") if c["id"] == a][0]["label"] == "e2e row label":
                break
            page.wait_for_timeout(200)
        assert [c for c in api(f"/api/runs/{_run()}/collisions") if c["id"] == a][0]["label"] == "e2e row label"
        assert page.input_value(f"{row} .coll-label") == "e2e row label"
        # the group folds, the run header stays
        page.click(f"{GROUP}[data-run='{_run()}'] summary")
        assert not page.is_visible(row)
        page.click(f"{GROUP}[data-run='{_run()}'] summary")
        assert page.is_visible(row)
        page.once("dialog", lambda d: d.accept())
        page.click(f"{row} .coll-del")
        page.wait_for_selector(row, state="detached", timeout=20_000)
        made.remove(a)
        assert a not in _ids()
        assert not page.errors, page.errors
    finally:
        _drop(made)


# ---- v26.2.11: effective object distance (note 3) and the dotted-override controls of the re-run form
def test_horizon_off_greys_out_the_ground_object_distances(page):
    rq = api(f"/api/runs/{_run()}")["request"]
    open_lab(page, rq["recording"], t=5, run=_run())
    page.wait_for_selector("#objDistSel")
    disabled = lambda: page.evaluate("() => [...document.querySelectorAll('#objDistSel option')].filter((o) => o.disabled).map((o) => o.value)")
    page.select_option("#horizonSel", "true")
    page.select_option("#objDistSel", "ground-contact")
    assert disabled() == [] and page.is_hidden("#objDistHint")
    page.select_option("#horizonSel", "false")                       # a ground mode selected: falls back to depth, with the hint
    assert page.input_value("#objDistSel") == "depth"
    assert sorted(disabled()) == ["ground+depth", "ground-contact"]
    assert page.is_visible("#objDistHint") and "falls back to depth" in page.inner_text("#objDistHint")
    page.select_option("#horizonSel", "true")
    assert disabled() == [] and page.is_hidden("#objDistHint")


def test_rerun_form_overrides_are_sent_and_the_row_shows_tags_and_the_effective_mode(page):
    made = []
    rq = api(f"/api/runs/{_run()}")["request"]
    try:
        open_lab(page, rq["recording"], t=5, run=_run())
        page.wait_for_selector(f"{GROUP}[data-run='{_run()}'] .coll-row")
        # v26.2.12: the defaults follow the config, so pick, per control, the first value that is NOT the default
        cfg = api("/api/config/collision")
        defaults = {"#ovSource": cfg["source"]["mode"], "#ovPredictive": "on" if cfg["speech"]["predictive"]["enabled"] else "off",
                    "#ovHeading": cfg["ego"]["headingSource"], "#ovHorizon": cfg["horizon"]["source"], "#ovCadence": cfg["ego"]["cadenceSource"]}
        keys = {"#ovSource": ("source.mode", "source"), "#ovPredictive": ("speech.predictive.enabled", "predictive"),
                "#ovHeading": ("ego.headingSource", "heading"), "#ovHorizon": ("horizon.source", "horizon"), "#ovCadence": ("ego.cadenceSource", "cadence")}
        want, tags_want = {}, []
        for sel, (key, short) in keys.items():
            opts = page.eval_on_selector_all(f"{sel} option", "(os) => os.map((o) => o.value)")
            v = next(o for o in opts if o != defaults[sel])
            page.select_option(sel, v)
            want[key] = {"on": True, "off": False}.get(v, v)
            tags_want.append(f"{short} {v}")
        cid = _rerun(page); made.append(cid)
        got = next(c for c in api(f"/api/runs/{_run()}/collisions") if c["id"] == cid)
        assert got["overrides"] == {"collision": want}
        tags = page.locator(f"{_row(cid)} .coll-ovtag").all_inner_texts()
        assert tags == tags_want, tags
        # the default option is marked "(default)" (no separate "config default" entry); choosing it sends nothing
        for sel, dv in defaults.items():
            labels = page.locator(f"{sel} option").all_inner_texts()
            assert not any("config default" in t for t in labels), labels
            assert [t for t in labels if t.endswith(" (default)")] == [page.locator(f"{sel} option[value='{dv}']").inner_text()], (sel, labels)
            page.select_option(sel, dv)
        plain = _rerun(page); made.append(plain)
        assert next(c for c in api(f"/api/runs/{_run()}/collisions") if c["id"] == plain)["overrides"] == {}
        assert page.locator(f"{_row(plain)} .coll-ovtag").count() == 0 or "objDist" in page.locator(f"{_row(plain)} .coll-ovtag").first.get_attribute("data-tag")

        # a ground mode with the horizon off (stored settings): accepted, the doc and the hazards carry the effective mode, the row says it
        stored = api(f"/api/recordings/{rq['recording']}/settings")
        keep = {k: stored[k] for k in ("objectDistance", "useHorizon")}
        try:
            api(f"/api/recordings/{rq['recording']}/settings", "PUT", {**stored, "objectDistance": "ground-contact", "useHorizon": False})
            d = collision_job(_run()); made.append(d["id"])
            assert d["status"] == "done" and d["objectDistanceEffective"] == "depth" and d["resolved"]["objectDistanceEffective"] == "depth"
            hz = api(f"/api/runs/{_run()}/hazards?from=0&to=2&collision={d['id']}")
            assert hz["settings"]["objectDistanceEffective"] == "depth" and hz["settings"]["objectDistance"] == "ground-contact"
            page.reload(); page.wait_for_selector(_row(d["id"]), timeout=30_000)
            assert "ground-contact -> depth (horizon off)" in page.inner_text(_row(d["id"]))
        finally:
            api(f"/api/recordings/{rq['recording']}/settings", "PUT", {**stored, **keep})
        # an unsupported value of a known key is still refused
        with pytest.raises(AssertionError, match="422"):
            api(f"/api/runs/{_run()}/collision", "POST", {"overrides": {"collision": {"source.mode": "nope"}}})
        assert not page.errors, page.errors
    finally:
        _drop(made)


# ---- v26.5.8 follow-up: the only collision run of a run can be deleted; the run stays playable and re-runs to the next id
@pytest.fixture
def short_run():
    """A short run of its own (0-8 s, 6 fps) so the shared session run keeps its collision run; its directory is removed afterwards."""
    import os
    import shutil
    import time
    from conftest import scaled
    model = next(m["path"] for m in api("/api/models")["models"] if m["default"])
    known = {r["id"] for r in api("/api/runs")}
    run = api("/api/runs", "POST", {"recording": test_lab.LONG_REC, "start": 0, "end": 8, "fps": 6, "model": model})
    created = run["id"] not in known
    t0 = time.time()
    while run["status"] not in ("done", "error", "cancelled") and time.time() - t0 < scaled(300):
        time.sleep(1)
        run = api(f"/api/runs/{run['id']}")
    assert run["status"] == "done", run
    yield run["id"]
    path = os.path.join(test_lab.LAB_DIR_MOUNT, "runs", run["id"]) if test_lab.LAB_DIR_MOUNT else ""
    if created and path and os.path.isdir(path):
        shutil.rmtree(path)


def test_the_only_collision_run_can_be_deleted_the_run_stays_playable_and_a_rerun_gets_the_next_id(page, short_run):
    rid = short_run
    row = lambda cid: f'{GROUP}[data-run="{rid}"] .coll-row[data-cid="{cid}"]'
    assert [c["id"] for c in api(f"/api/runs/{rid}/collisions")] == ["c1"]
    open_lab(page, test_lab.LONG_REC, run=rid, t=2)
    page.wait_for_selector(row("c1"))
    assert page.is_enabled(f"{row('c1')} .coll-del")                     # enabled although it is the only one
    msgs = []
    page.once("dialog", lambda d: (msgs.append(d.message), d.accept()))
    page.click(f"{row('c1')} .coll-del")
    page.wait_for_selector(row("c1"), state="detached", timeout=20_000)
    assert "only collision run" in msgs[0]
    assert api(f"/api/runs/{rid}/collisions") == []
    assert api(f"/api/runs/{rid}")["collisions"] == []
    # the run stays open and playable: no collision shown, no overlays, no errors
    page.wait_for_function("() => document.querySelector('#runBadge').textContent.includes('(none)')", timeout=20_000)
    assert page.locator(f"{GROUP}[data-run='{rid}'] .coll-row").count() == 0
    seek(page, 3)
    page.evaluate("document.querySelector('#video').play()")
    page.wait_for_timeout(1500)
    page.evaluate("document.querySelector('#video').pause()")
    assert page.evaluate("document.querySelector('#video').currentTime") > 3
    assert page.locator(ROWS).count() == 0
    # the collision endpoints answer cleanly
    for url in ("events.json", "hazards.json"):
        with pytest.raises(AssertionError, match="404"):
            api(f"/api/runs/{rid}/{url}")
    assert api(f"/api/runs/{rid}/worldmap") == {"exists": False}
    # Re-run collision makes the next id (c1 stays burnt)
    page.click("#rerunBtn")
    page.wait_for_function("(r) => document.querySelector(`#runList li.run-group[data-run=\"${r}\"] .coll-row.sel[data-cid=\"c2\"]`)",
                           arg=rid, timeout=120_000)
    assert [c["id"] for c in api(f"/api/runs/{rid}/collisions")] == ["c2"] and api(f"/api/runs/{rid}")["collisionSeq"] == 2
    assert not page.errors, page.errors
