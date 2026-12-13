"""The live preview must draw exactly what the exported video shows.

Runs the real render.py with drawing and ffmpeg intercepted, records every photo drawn in
every frame, and compares that with frontend/src/zoom.ts run under Node.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

import render
from conftest import jpeg

NODE = shutil.which("node")
SCRIPT = Path(__file__).with_name("zoom_frames.mjs")

CASES = {
    "five photos, mixed timings": {
        "spots": [{"x": 0.1, "y": 0.1, "s": 0.2}, {"x": 0.6, "y": 0.2, "s": 0.18}, {"x": 0.3, "y": 0.6, "s": 0.15},
                  {"x": 0.7, "y": 0.65, "s": 0.2}, {"x": 0.45, "y": 0.4, "s": 0.12}],
        "seconds": [1.4, 0.5, 2.5, 6, 1.5],
    },
    "extremes": {"spots": [{"x": 0, "y": 0, "s": 0.05}, {"x": 0.4, "y": 0.4, "s": 0.6}], "seconds": [0.5, 3.3]},
    "fifteen photos": {"spots": [{"x": 0.05 * (i % 8), "y": 0.04 * (i % 9), "s": 0.12 + 0.02 * (i % 5)}
                                 for i in range(15)], "seconds": [2] * 15},
}


def record_python(case, tmp_path, monkeypatch):
    paths = []
    for i in range(len(case["spots"])):
        path = tmp_path / f"p{i}.jpg"
        path.write_bytes(jpeg((10 * i, 0, 0), (200, 140)))
        paths.append(path)
    owner, frames, current = {}, [], []
    original = render.load_cover

    def load_cover(path, w, h):
        levels = original(path, w, h)
        for level in levels:
            owner[id(level)] = paths.index(path)
        return levels

    def warp(src, m, size, dst=None, flags=None, borderMode=None):
        current.append({"i": owner[id(src)], "x": float(m[0][2]), "y": float(m[1][2]),
                        "w": float(m[0][0]) * src.shape[1], "level_w": int(src.shape[1])})

    class FakeFFmpeg:
        class stdin:
            write = staticmethod(lambda data: (frames.append(list(current)), current.clear()))
            close = staticmethod(lambda: None)

        def wait(self):
            return 0

        def kill(self):
            pass

    with monkeypatch.context() as patch:  # undone before Node runs: subprocess is shared
        patch.setattr(render, "load_cover", load_cover)
        patch.setattr(render.cv2, "warpAffine", warp)
        patch.setattr(render.subprocess, "Popen", lambda *a, **k: FakeFFmpeg())
        render.render(paths, [(s["x"], s["y"], s["s"]) for s in case["spots"]], tmp_path / "unused.mp4",
                      seconds=case["seconds"])
    return frames


@pytest.mark.skipif(NODE is None, reason="node not installed")
@pytest.mark.parametrize("name", CASES)
def test_preview_matches_render(name, tmp_path, monkeypatch):
    case = CASES[name]
    python = record_python(case, tmp_path, monkeypatch)
    preview = json.loads(subprocess.run([NODE, str(SCRIPT)], input=json.dumps(case), capture_output=True,
                                        text=True, check=True).stdout)
    assert len(python) == len(preview), "different number of frames"
    for n, (a, b) in enumerate(zip(python, preview)):
        assert [d["i"] for d in a] == [d["i"] for d in b], f"frame {n}: different photos drawn"
        assert [d["level_w"] for d in a] == [d["level_w"] for d in b], f"frame {n}: different detail level"
        for p, q in zip(a, b):
            for key in ("x", "y", "w"):
                assert abs(p[key] - q[key]) <= 1e-4 * max(1.0, abs(p[key])), f"frame {n}: {key} differs"
    # The video never loops: photos only nest downward, it starts on photo 1 and ends on the last one.
    assert all(all(b["i"] == a["i"] - 1 for a, b in zip(f, f[1:])) for f in python)
    assert python[-1][0]["i"] == len(case["spots"]) - 1 and abs(python[-1][0]["w"] - 1080) < 1e-3
