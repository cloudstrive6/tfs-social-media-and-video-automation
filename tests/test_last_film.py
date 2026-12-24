"""A fix round never loses a finished film (a long sample ended with no video, 2026-12-24)."""
import json

import pytest


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TFS_DATA_DIR", str(tmp_path))
    yield tmp_path


def _report(**kw):
    from tfs.models import ReviewReport
    base = dict(passed=False, major_audio=False, major_scenes=[], redo_images={}, redo_audio={}, warnings=["w"],
                appeal=7, hook_frame=7, summary="s")
    return ReviewReport(**(base | kw))


def _folder(data_dir, lines=(3, 6, 8)):
    d = data_dir / "items" / "lf"
    (d / "audio").mkdir(parents=True)
    (d / "work").mkdir()
    (d / "video.mp4").write_bytes(b"first film")
    (d / "starts.json").write_text("[0.0]")
    for i in lines:
        (d / "audio" / f"{i:03d}.mp3").write_bytes(b"a")
        (d / "audio" / f"{i:03d}.json").write_text("{}")
    return d


LONG = {"id": "sample-lf", "kind": "long_form", "data": {"sample": True}}


class Books:
    def __init__(self, left, exhausted=False):
        self.n = {"left": left, "exhausted": exhausted, "ends": "17:00", "limit": 100, "set_aside": 24}

    def room(self, who, now):
        return self.n


def _voice(monkeypatch, ledger, provider="gemini"):
    from tfs import pipeline
    from tfs.media import tts_gemini, voice_requests, voice_units
    monkeypatch.setattr(voice_requests, "from_config", lambda: ledger)
    monkeypatch.setattr(pipeline, "channel", lambda: {"tts": {"provider": provider}})
    monkeypatch.setattr(tts_gemini, "_cfg", lambda: {"takes": 2})
    monkeypatch.setattr(voice_units, "on", lambda kind: False)


def _draw(monkeypatch, d, film):
    """The scene look's build with a stubbed picture: `film` bytes, or an error raised half-way through the mux."""
    from tfs import pipeline

    def make(item, folder, script, hook):
        (d / "work").mkdir(exist_ok=True)
        (d / "work" / "video.mp4").write_bytes(b"half" if isinstance(film, Exception) else film)
        if isinstance(film, Exception):
            raise film
        return [0.0]

    monkeypatch.setattr(pipeline, "_scenes_video", make)
    return pipeline._build_scenes({"id": "v", "kind": "vertical"}, d, None, HOOK)


HOOK = type("Hook", (), {"on_screen_hook_text": "HOOK"})()


def test_the_film_stays_until_the_new_one_is_finished(data_dir, monkeypatch):
    from tfs import pipeline

    d = _folder(data_dir)
    assert pipeline._film_ready(d)                     # an item from before film.json: its film stands
    for _ in range(2):
        pipeline._apply_video_fixes(d, _report(redo_images={"8": "fix the date"}))
        assert (d / "video.mp4").read_bytes() == b"first film" and not pipeline._film_ready(d)
    for error in (pipeline.VoiceDeferred("no voice today"), OSError("ffmpeg died")):
        with pytest.raises(type(error)):
            _draw(monkeypatch, d, error)
        assert (d / "video.mp4").read_bytes() == b"first film" and not pipeline._film_ready(d)
    _draw(monkeypatch, d, b"second film")
    assert (d / "video.mp4").read_bytes() == b"second film" and pipeline._film_ready(d)
    _draw(monkeypatch, d, b"never drawn")              # ready: not drawn again
    assert (d / "video.mp4").read_bytes() == b"second film"


def test_a_thumbnail_fix_does_not_ask_for_a_new_film(data_dir):
    from tfs import pipeline

    d = _folder(data_dir)
    pipeline._apply_video_fixes(d, _report(redo_images={"thumbnail": "text cut"}))
    assert pipeline._film_ready(d) and pipeline._film(d)["asked"] == 1


def test_no_refused_take_or_thumbnail_is_used_when_the_bucket_brings_it_back(data_dir):
    from tfs import pipeline

    d = _folder(data_dir)
    clip, thumb = d / "audio" / "006.mp3", d / "thumbnail.jpg"
    thumb.write_bytes(b"cut text")
    voice = _report(major_scenes=["6"], redo_audio={"6": ""}, redo_images={"thumbnail": "text cut"})
    pipeline._apply_video_fixes(d, voice)
    clip.write_bytes(b"b")                             # the second take is refused as well
    pipeline._apply_video_fixes(d, _report(major_scenes=["6"], redo_audio={"6": ""}))
    for take in (b"a", b"b"):                          # state.push never deletes: either may come back
        clip.write_bytes(take)
        thumb.write_bytes(b"cut text")
        pipeline._drop_refused(d)
        assert not clip.exists() and not thumb.exists()
    clip.write_bytes(b"a new take")
    pipeline._drop_refused(d)
    assert clip.exists()


def test_a_reverted_polish_pass_leaves_the_reviewed_film_ready(data_dir):
    from tfs import pipeline

    d = _folder(data_dir)
    snap = pipeline._snapshot(d)
    pipeline._apply_video_fixes(d, _report(redo_images={"8": "nicer"}))
    pipeline._restore(d, snap)
    assert pipeline._film_ready(d) and (d / "video.mp4").read_bytes() == b"first film"


class Runs:
    """_reviewed over several runs of one item: every build, review and fix is written down; `stop` ends a build."""

    def __init__(self, data_dir, monkeypatch, reports):
        from tfs import db, pipeline, qa
        self.d, self.log, self.reports, self.stop, self.p = _folder(data_dir), [], iter(reports), set(), pipeline
        db.upsert_item("lf", "long_form", "2026-12-24T19:15:00+08:00", "planned", {})
        self.item = db.get_item("lf")
        monkeypatch.setattr(qa, "safe", lambda fn, built: self.log.append(f"review {built}") or next(self.reports))
        monkeypatch.setattr(qa, "enabled", lambda: True)
        monkeypatch.setattr(qa, "cfg", lambda: {"max_fix_rounds": 2})
        monkeypatch.setattr(pipeline, "_time_left", lambda: 5 * 3600.0)
        monkeypatch.setattr(pipeline.notify, "send", lambda *a, **k: None)

    def build(self):
        self.p._drop_refused(self.d)
        n = self.p._film(self.d)["asked"]
        if not self.p._film_ready(self.d):
            if n in self.stop:
                raise self.p.VoiceDeferred("no voice")
            (self.d / "work").mkdir(exist_ok=True)
            (self.d / "work" / "video.mp4").write_bytes(b"film %d" % n)
            self.p._film_done(self.d, [0.0])
            self.log.append(f"film{n}")
        return f"film{n}"

    def fix(self, report):
        self.log.append("fix")
        self.p._apply_video_fixes(self.d, report)

    def run(self):
        self.log.clear()
        return self.p._reviewed(self.item, self.d, self.build, lambda b: None, self.fix)


def test_a_resumed_run_goes_on_from_the_round_it_stopped_in(data_dir, monkeypatch):
    bad = _report(redo_images={"8": "x"})
    runs = Runs(data_dir, monkeypatch, [bad, bad, _report(passed=True, appeal=9)])
    runs.stop = {2}
    with pytest.raises(runs.p.VoiceDeferred):
        runs.run()
    assert runs.log == ["review film0", "fix", "film1", "review film1", "fix"]
    assert (runs.d / "video.mp4").read_bytes() == b"film 1"                  # the newest finished film is kept
    with pytest.raises(runs.p.VoiceDeferred):
        runs.run()
    assert runs.log == []                                                     # nothing paid for twice
    runs.stop = set()
    built, report = runs.run()
    assert (built, report.passed, runs.log) == ("film2", True, ["film2", "review film2"])
    assert runs.run()[0] == "film2" and runs.log == []                        # a later step stopped: the reviewed film stands


def test_a_saved_pass_never_stands_for_a_film_it_did_not_judge(data_dir, monkeypatch):
    """An item from before film.json, with a failed and a passed review on file: its fix makes a new film."""
    runs = Runs(data_dir, monkeypatch, [_report(passed=True, appeal=9)])
    (runs.d / "qa_r0.json").write_text(_report(redo_images={"8": "x"}).model_dump_json(), encoding="utf-8")
    (runs.d / "qa_r1.json").write_text(_report(passed=True, appeal=9).model_dump_json(), encoding="utf-8")
    assert runs.run()[0] == "film1" and runs.log == ["fix", "film1", "review film1"]


@pytest.mark.parametrize("keeps", [True, False])
def test_a_polish_pass_and_a_later_resume(data_dir, monkeypatch, keeps):
    low = _report(passed=True, appeal=5, improve={"8": "nicer"})
    runs = Runs(data_dir, monkeypatch, [low, _report(passed=keeps, appeal=8 if keeps else 4)])
    want = "film1" if keeps else "film0"
    runs.run()
    assert (runs.d / "video.mp4").read_bytes() == (b"film 1" if keeps else b"first film")
    assert runs.p._film_ready(runs.d)
    built, report = runs.run()                         # a later step stopped: nothing is drawn or judged again
    assert built == want and runs.log == []


def test_an_atlas_note_waits_when_the_planner_stops(data_dir, monkeypatch):
    from tfs import pipeline
    from tfs.media import atlas_plan
    from tfs.models import AtlasPlan

    d = _folder(data_dir)
    plan = AtlasPlan.model_construct()
    (d / "atlas.json").write_text("{}", encoding="utf-8")
    fixes = {"images": {"8": "wrong map"}, "attempts": {"8": 1}}
    (d / "qa_fixes.json").write_text(json.dumps(fixes), encoding="utf-8")
    monkeypatch.setattr(AtlasPlan, "model_validate_json", classmethod(lambda cls, text: plan))
    monkeypatch.setattr(pipeline.tts, "synthesize", lambda *a, **k: [])
    monkeypatch.setattr(pipeline, "_voiced", lambda *a: [])
    monkeypatch.setattr(pipeline, "_check_names", lambda *a: None)
    monkeypatch.setattr(atlas_plan, "assemble", lambda *a: (None, [0.0], 1.0, []))
    asked = []

    def stops(*a, notes="", **k):
        asked.append(notes)
        raise pipeline.UsageLimitError("limit")

    monkeypatch.setattr(pipeline.packaging, "atlas_plan", stops)
    script = type("S", (), {"scenes": []})()
    item = {"id": "v", "kind": "vertical", "anchor_at": "2026-12-24T19:15:00+08:00", "data": {}}
    for _ in range(2):
        with pytest.raises(pipeline.UsageLimitError):
            pipeline._atlas_video(item, d, script, (1080, 1920))
    assert len(asked) == 2 and all("scene 8: wrong map" in n for n in asked) and (d / "atlas.json").exists()


def test_a_run_stopped_in_an_extra_voice_round_resumes_there(data_dir, monkeypatch):
    voice = _report(major_audio=True, major_scenes=["6"], redo_audio={"6": ""})
    runs = Runs(data_dir, monkeypatch, [voice, voice, voice, voice, _report(passed=True, appeal=9)])
    runs.stop = {4}
    with pytest.raises(runs.p.VoiceDeferred):
        runs.run()
    assert runs.log[-2:] == ["review film3", "fix"]
    runs.stop = set()
    built, report = runs.run()
    assert (built, report.passed, runs.log) == ("film4", True, ["film4", "review film4"])


def test_a_long_video_voices_only_the_major_lines_again(data_dir):
    from tfs import pipeline

    d = _folder(data_dir)
    report = _report(major_audio=True, major_scenes=["6"], redo_audio={"3": "", "6": "ika-apat", "8": ""})
    pipeline._apply_video_fixes(d, pipeline._long_fixes(LONG, report))
    assert sorted(p.name for p in (d / "audio").iterdir()) == ["003.json", "003.mp3", "008.json", "008.mp3"]
    assert json.loads((d / "qa_fixes.json").read_text(encoding="utf-8"))["audio"] == {"6": "ika-apat"}
    assert pipeline._long_fixes({"id": "v", "kind": "vertical"}, report) is report       # a Short is as before


@pytest.mark.parametrize("ledger, waits", [(Books(1), True), (Books(2), False), (Books(50, True), True), (None, False)])
def test_a_fix_round_asks_for_the_voice_first(data_dir, monkeypatch, ledger, waits):
    from tfs import pipeline
    from tfs.media import voice_units

    _voice(monkeypatch, ledger)
    one = _report(major_audio=True, major_scenes=["6"], redo_audio={"6": ""})        # one line, two takes
    if waits:
        with pytest.raises(pipeline.RoundDeferred, match="waits for the voice"):
            pipeline._voice_room(LONG, one)
    else:
        pipeline._voice_room(LONG, one)
    beside = _report(major_scenes=["6", "7"], redo_audio={"6": "", "7": ""})
    monkeypatch.setattr(voice_units, "on", lambda kind: True)
    if ledger and ledger.n["left"] == 2:               # a merged take first, then singly: more than two takes a line
        with pytest.raises(pipeline.RoundDeferred, match="up to 8 requests"):
            pipeline._voice_room(LONG, beside)
    many = {str(i): "" for i in range(60)}             # more than a day holds: a whole free day is enough to start
    if ledger and ledger.n["left"] == 2:
        monkeypatch.setitem(ledger.n, "left", 76)
        pipeline._voice_room(LONG, _report(major_scenes=list(many), redo_audio=many))
    pipeline._voice_room(LONG, _report(redo_images={"8": "x"}))                      # no line: nothing to ask
    pipeline._voice_room({"id": "v", "kind": "vertical"}, one)                       # a Short keeps its own reserve


def test_an_unreadable_ledger_makes_the_round_wait(data_dir, monkeypatch):
    from tfs import pipeline
    from tfs.media import voice_requests

    class Broken:
        def room(self, who, now):
            raise voice_requests.LedgerError("down")

    _voice(monkeypatch, Broken())
    with pytest.raises(pipeline.RoundDeferred, match="cannot be read"):
        pipeline._voice_room(LONG, _report(major_scenes=["6"], redo_audio={"6": ""}))


def test_the_whole_round_leaves_the_film_alone_when_the_voice_is_short(data_dir, monkeypatch):
    """The failed sample again, through _produce_video: one major line, 19 small ones, no requests left."""
    from tfs import db, pipeline, qa
    from tfs.models import FactCheck, HookReview, Scene, Script

    d = _folder(data_dir)
    script = Script(scenes=[Scene(id=6, chapter="", speaker="NARRATOR", text="Isang linya.", visual="")], sources=[])
    (d / "narration.json").write_text(script.model_dump_json(), encoding="utf-8")
    db.upsert_item("sample-lf", "long_form", "2026-12-24T19:15:00+08:00", "planned", {"sample": True})
    hook = HookReview.model_construct(on_screen_hook_text="HOOK")
    monkeypatch.setattr(pipeline, "_script", lambda *a: (script, hook))
    monkeypatch.setattr(pipeline, "cached", lambda path, schema, make: script if schema is Script
                        else FactCheck.model_construct(on_screen_hook_text="", script=script) if schema is FactCheck else make())
    monkeypatch.setattr(pipeline, "_gate", lambda *a: True)
    monkeypatch.setattr(pipeline.relative_day, "judged", lambda d: False)
    monkeypatch.setattr(pipeline, "_build_video", lambda *a: ("v", [0.0], None, ""))
    monkeypatch.setattr(pipeline, "_time_left", lambda: 5 * 3600.0)
    monkeypatch.setattr(qa, "enabled", lambda: True)
    monkeypatch.setattr(qa, "cfg", lambda: {"max_fix_rounds": 2})
    monkeypatch.setattr(qa, "safe", lambda fn, b: _report(major_audio=True, major_scenes=["6"],
                                                          redo_audio={"3": "", "6": "", "8": ""}))
    _voice(monkeypatch, Books(1))
    with pytest.raises(pipeline.RoundDeferred, match="up to 2 requests and 1 are left"):
        pipeline._produce_video(db.get_item("sample-lf"), d, "dossier")
    assert (d / "video.mp4").read_bytes() == b"first film" and len(list((d / "audio").iterdir())) == 6


def test_a_stopped_sample_hands_over_the_last_film_and_the_true_reason(data_dir, monkeypatch):
    from tfs import db, notify, pipeline, sample

    def made(iid):
        d = pipeline.item_dir(iid)
        d.mkdir(parents=True, exist_ok=True)
        (d / "video.mp4").write_bytes(b"first film")
        pipeline._note_wait(d, pipeline.RoundDeferred("waits for the voice: 1 left"))
        return False

    monkeypatch.setattr(sample.trend_scout, "run", lambda: None)
    monkeypatch.setattr(sample.editor, "plan", lambda units: [db.upsert_item(
        u.id, u.kind, "2026-12-24T19:15:00+08:00", "planned", {"working_title": "t"}) or u for u in units])
    monkeypatch.setattr(pipeline, "produce", made)
    monkeypatch.setattr(notify, "send_video", lambda *a, **k: None)
    monkeypatch.delenv("TFS_SAMPLE_TOPIC", raising=False)
    out = sample._run("long_form")
    assert (out / "video.mp4").read_bytes() == b"first film"
    assert (out / "REJECTED.txt").read_text(encoding="utf-8") == "planned: waits for the voice: 1 left"


def test_a_waiting_item_keeps_its_record_and_writes_down_why(data_dir, monkeypatch):
    from tfs import db, pipeline

    db.upsert_item("lf", "long_form", "2026-12-24T19:15:00+08:00", "planned", {})
    monkeypatch.setattr(pipeline, "paused_kinds", lambda: [])
    monkeypatch.setattr(pipeline.writers, "research", lambda item: "dossier")

    def waits(*a):
        raise pipeline.RoundDeferred("lf: the next fix round waits for the voice")

    monkeypatch.setattr(pipeline, "_produce_video", waits)
    before = db.get_item("lf")
    assert pipeline.produce("lf") is False and db.get_item("lf") == before
    assert (pipeline.item_dir("lf") / pipeline.WAITS).read_text(encoding="utf-8").endswith("waits for the voice")
    assert pipeline.produce("lf") is False             # and a run that stops for a usage limit writes its own reason
    monkeypatch.setattr(pipeline, "_alert_once", lambda *a: None)

    def limit(*a):
        raise pipeline.UsageLimitError("model limit")

    monkeypatch.setattr(pipeline, "_produce_video", limit)
    pipeline.produce("lf")
    assert (pipeline.item_dir("lf") / pipeline.WAITS).read_text(encoding="utf-8") == "model limit"
    monkeypatch.setattr(pipeline, "_produce_video", lambda *a: None)
    pipeline.produce("lf")
    assert (pipeline.item_dir("lf") / pipeline.WAITS).read_text(encoding="utf-8") == ""
