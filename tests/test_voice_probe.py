from pathlib import Path

from tfs import sample, voice_probe
from tfs.media import tts, voice_units
from tfs.media.tts import Clip


def test_the_probe_voices_the_same_lines_merged_then_singly_and_restores_the_switch(tmp_path, monkeypatch):
    seen, real = [], voice_units._raw

    def fake(scenes, out_dir, item=None, deadline=None, kind=None, sample=False):
        seen.append((out_dir.name, item, kind, sample, voice_units.on(kind), [s.text for s in scenes]))
        if out_dir.name == "single":
            raise RuntimeError("no room today")
        return [Clip(out_dir / f"{s.id:03d}.wav", 1.5, [("a", 0.0, 0.5)]) for s in scenes]

    monkeypatch.setattr(tts, "synthesize", fake)
    out = voice_probe.run(tmp_path / "sample_out")
    assert seen == [("merged", "voice-probe-merged", "long_form", True, True, voice_probe.LINES),
                    ("single", "voice-probe-single", "long_form", True, False, voice_probe.LINES)]
    assert voice_units._raw is real and voice_units.on("long_form") is False     # the switch in the config is untouched
    import json
    report = json.loads((out / "probe.json").read_text(encoding="utf-8"))
    assert [c["file"] for c in report["merged"]] == [f"merged/00{i}.wav" for i in range(1, 6)]
    assert report["single"] == {"error": "RuntimeError: no room today"} and report["lines"] == voice_probe.LINES
    assert (out / "probe.log").exists()


def test_the_sample_command_runs_the_probe_and_nothing_else(tmp_path, monkeypatch):
    monkeypatch.setenv("TFS_SAMPLE_TOPIC", "voice-probe")
    monkeypatch.setattr(sample, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(voice_probe, "run", lambda out: out)
    monkeypatch.setattr(sample.editor, "plan", lambda units: (_ for _ in ()).throw(AssertionError("no piece is planned")))
    assert sample._run("long_form") == Path(tmp_path) / "sample_out"
