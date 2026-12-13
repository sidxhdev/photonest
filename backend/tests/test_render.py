"""Real renders with ffmpeg: length, the still ending, no wrap-around, progress and failures."""
import subprocess

import cv2
import numpy as np
import pytest

import render
from conftest import jpeg

pytestmark = pytest.mark.skipif(subprocess.run(["which", "ffmpeg"], capture_output=True).returncode != 0,
                                reason="ffmpeg not installed")

RED, GREEN, BLUE = (255, 0, 0), (0, 192, 0), (0, 0, 255)


@pytest.fixture
def photos(tmp_path):
    paths = []
    for i, color in enumerate([RED, GREEN, BLUE]):
        path = tmp_path / f"p{i}.jpg"
        path.write_bytes(jpeg(color, (1080, 756)))
        paths.append(path)
    return paths


def frames_of(path):
    cap = cv2.VideoCapture(str(path))
    frames = []
    while True:
        ok, frame = cap.read()
        if not ok:
            return frames
        frames.append(frame.astype(np.int16))


def share(frame, rgb):
    """Fraction of the picture close to an RGB colour (frames are BGR)."""
    target = np.array(rgb[::-1])
    return float((np.abs(frame - target).max(axis=2) < 60).mean())


def test_video_length_start_and_still_ending(photos, tmp_path):
    out = tmp_path / "out.mp4"
    progress = []
    render.render(photos, [(0.4, 0.4, 0.2)] * 3, out, seconds=[1, 1, 1], on_progress=progress.append)
    frames = frames_of(out)
    assert len(frames) == 90  # one frame count per photo: round(seconds * 30)
    assert share(frames[0], RED) > 0.99  # starts on photo 1 alone: the last photo is not inside it
    assert all(share(f, BLUE) == 0 for f in frames[:30])
    assert share(frames[-1], BLUE) > 0.9  # ends on the last photo
    still = max(np.abs(frames[i] - frames[i + 1]).mean() for i in range(60, 89))
    assert still < 0.5  # the last photo's time is a still hold, not a zoom
    assert progress == sorted(progress) and progress[-1] == 1.0


def test_ffmpeg_failure_raises_and_leaves_no_process(photos, tmp_path):
    with pytest.raises(RuntimeError, match="ffmpeg failed"):
        render.render(photos[:2], [(0.4, 0.4, 0.2)] * 2, tmp_path / "out.mp4", width=1081, seconds=[0.5, 0.5])
    leftovers = subprocess.run(["pgrep", "-f", str(tmp_path / "out.mp4")], capture_output=True, text=True).stdout
    assert leftovers == ""
