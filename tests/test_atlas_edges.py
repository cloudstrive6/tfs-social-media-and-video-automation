"""Black edge bars (2026-11-30): HyperFrames' fast JPEG capture lost the right 8 px of every 1080 px vertical, so the
render pads the page to a multiple of 16 and crops in the H.264 stream; edge_bars() catches it if it ever returns."""
from __future__ import annotations

import shutil
import subprocess

import pytest

from tfs.media import atlas

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def _clip(path, vf=""):
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=2"]
    if vf:
        cmd += ["-vf", vf]
    subprocess.run(cmd + ["-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def test_a_black_column_at_the_right_edge_is_caught(tmp_path):
    bad = _clip(tmp_path / "bad.mp4", "drawbox=x=iw-8:y=0:w=8:h=ih:color=black:t=fill")
    assert atlas.edge_bars(bad) == ["right"]


def test_a_clean_frame_has_no_edge_bars(tmp_path):
    assert atlas.edge_bars(_clip(tmp_path / "ok.mp4")) == []


def test_capture_is_padded_to_a_multiple_of_16_and_the_stage_keeps_its_size(tmp_path):
    assert (atlas._pad16(1080), atlas._pad16(1920), atlas._pad16(1088)) == (1088, 1920, 1088)
    sp = atlas.spec("x", (1080, 1920), [], [], 1.0)
    html = atlas.build_project(sp, tmp_path / "p", capture=(1088, 1920)).read_text(encoding="utf-8")
    assert 'data-width="1088" data-height="1920" style="width:1080px;height:1920px"' in html
    plain = atlas.build_project(sp, tmp_path / "q").read_text(encoding="utf-8")
    assert 'data-width="1080" data-height="1920" style="width:1080px;height:1920px"' in plain
