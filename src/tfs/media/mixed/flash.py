"""Mixed format: how often a video flashes, measured on its real frames.

A flash is a pair of opposite changes in the same place, as in WCAG 2 (2.3.1). For brightness, each change is at least
10% of full brightness and its darker side is under 80%. For red, one side of the change is a strong red, and the two
differ by more than 20 on WCAG's red scale. A flash counts when a quarter or more of the frame does it at once.
Anything over LIMIT flashes in any one second fails. Frames are shrunk first, so flicker finer than about 1/27 of the
frame is not measured. This is our own measurement, not a certified flash test.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .tools import BuildError

LIMIT = 3                         # flashes in any one second
AREA = 0.25                       # the part of the frame that has to change together
SHORT = 27                        # px on the short side of the frames that are measured
FPS = 60


@dataclass(frozen=True)
class Flashes:
    """The most flashes in any one second, and the second (its first frame) they were in."""
    general: int
    general_at: int
    red: int
    red_at: int

    @property
    def safe(self) -> bool:
        return self.general <= LIMIT and self.red <= LIMIT


def read(video: Path, size: tuple[int, int]) -> np.ndarray:
    """Every frame, shrunk: (frames, height, width, 3) as 0 to 1."""
    k = SHORT / min(size)
    w, h = round(size[0] * k), round(size[1] * k)
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"scale={w}:{h}:flags=area", "-f",
                        "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    if r.returncode or not r.stdout or len(r.stdout) % (w * h * 3):
        raise BuildError(f"{video.name} could not be read to measure flashes: "
                         f"{r.stderr.decode('utf-8', 'replace')[-300:]}")
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, h, w, 3).astype(np.float32) / 255


def _turns(values: np.ndarray, counts) -> np.ndarray:
    """For each frame and place, 1 or -1 when a large enough change up or down is complete, else 0. `counts(low,
    high, up)` says whether a change between two values counts. Slow changes add up until they turn back."""
    out = np.zeros(values.shape[:3], np.int8)
    low, high = values[0].copy(), values[0].copy()        # the furthest each place has been since its last change
    last = np.zeros(values.shape[1:3], np.int8)
    for n in range(1, len(values)):
        now = values[n]
        low, high = np.minimum(low, now), np.maximum(high, now)
        up = counts(low, now, True) & (last != 1)
        down = counts(now, high, False) & (last != -1)
        out[n][up], out[n][down & ~up] = 1, -1
        changed = up | down
        last = np.where(up, 1, np.where(down, -1, last)).astype(np.int8)
        # after a change, only how far it goes on in that direction, or comes back from there, matters
        low = np.where(changed, now, np.where(last == -1, np.minimum(low, now), low))
        high = np.where(changed, now, np.where(last == 1, np.maximum(high, now), high))
    return out


def _most(turns: np.ndarray) -> tuple[int, int]:
    """The most flashes in any one second, and where that second starts."""
    places = turns.shape[1] * turns.shape[2]
    frames, last, since = [], 0, 0
    for n in range(len(turns)):
        for way in (1, -1):
            # one change of the whole area may be spread over a few frames, as when a sheet slides across it
            together = (turns[max(since, n - 5):n + 1] == way).any(axis=0).sum() / places
            if together >= AREA and way != last:
                frames.append(n)
                last, since = way, n + 1  # never reuse an edge after counting its reversal
                break
    best, at = 0, 0
    for i, first in enumerate(frames):
        pairs = sum(1 for f in frames[i:] if f < first + FPS) // 2
        if pairs > best:
            best, at = pairs, first
    return best, at


def measure(frames: np.ndarray) -> Flashes:
    linear = np.where(frames <= 0.04045, frames / 12.92, ((frames + 0.055) / 1.055) ** 2.4)
    light = linear @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    general = _turns(light, lambda low, high, up: (high - low >= 0.1) & (low < 0.8))
    total = linear.sum(axis=-1)
    red = np.where(linear[..., 0] >= 0.8 * np.maximum(total, 1e-6),
                   np.maximum(0, linear[..., 0] - linear[..., 1] - linear[..., 2]) * 320, 0)
    strong = _turns(red, lambda low, high, up: high - low > 20)
    (a, at), (b, bt) = _most(general), _most(strong)
    return Flashes(a, at, b, bt)


def check(video: Path, size: tuple[int, int]) -> Flashes:
    """Measures a whole video. Raises BuildError if it flashes too often."""
    found = measure(read(video, size))
    if not found.safe:
        raise BuildError(f"{video.name} flashes too often: {found.general} in the second from frame "
                         f"{found.general_at}, and {found.red} red in the second from frame {found.red_at}; the most "
                         f"allowed is {LIMIT}")
    return found
