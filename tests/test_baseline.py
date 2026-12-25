"""Characterises tracker behaviour that must survive our changes. No MCP code involved."""
import array
import os
import shutil
import signal
import subprocess
import time
from itertools import pairwise

import pytest
from conftest import ROOT
from modfile import square_wave_module

SANITIZER_MARKS = (b"ERROR: AddressSanitizer", b"runtime error:")


def assert_clean(output: bytes) -> None:
    assert not any(mark in output for mark in SANITIZER_MARKS), output.decode(errors="replace")[:4000]


@pytest.mark.parametrize("variant", ["release", "asan"])
def test_sigint_exits_cleanly(tracker, variant):
    (tracker.cwd / "tone.mod").write_bytes(square_wave_module().to_bytes())
    proc = tracker.start("tone.mod", variant=variant)
    time.sleep(2)
    assert proc.poll() is None, "tracker died during startup"
    proc.send_signal(signal.SIGINT)
    output, _ = proc.communicate(timeout=10)
    assert proc.returncode == 0
    assert_clean(output)


def test_plays_expected_pitch(tracker):
    """C-3 on a 32-byte cycle must come out at 3546895/214/32 = 518 Hz from the real audio callback."""
    (tracker.cwd / "tone.mod").write_bytes(square_wave_module().to_bytes())
    tracker.start("tone.mod", variant="release", SDL_AUDIODRIVER="disk", SDL_DISKAUDIOFILE="out.raw")
    raw = tracker.cwd / "out.raw"
    deadline = time.monotonic() + 15
    while not raw.exists() or raw.stat().st_size < 48000 * 4 * 2:
        assert time.monotonic() < deadline, "no audio produced"
        time.sleep(0.1)
    left = array.array("h", raw.read_bytes()[: 48000 * 4 * 2])[0::2][48000:]
    rising = sum(1 for a, b in pairwise(left) if a < 0 <= b)
    assert abs(rising - 518) <= 3


def test_gui_renders_under_xvfb(tracker):
    xvfb = shutil.which("Xvfb") or str(ROOT / ".deps/prefix/usr/bin/Xvfb")
    if not os.path.exists(xvfb) or not shutil.which("import"):
        pytest.skip("needs Xvfb (scripts/bootstrap-deps.sh) and ImageMagick's import")
    read_fd, write_fd = os.pipe()
    tracker.spawn([xvfb, "-displayfd", str(write_fd), "-screen", "0", "1024x800x24"], pass_fds=[write_fd],
                  stderr=subprocess.DEVNULL)
    os.close(write_fd)
    with os.fdopen(read_fd) as pipe:
        display = ":" + pipe.readline().strip()
    tracker.start(variant="release", SDL_VIDEODRIVER="x11", DISPLAY=display)
    deadline = time.monotonic() + 15
    while True:
        shot = subprocess.run(["import", "-display", display, "-window", "root", "rgb:-"], capture_output=True, check=False,
                              timeout=10)
        if len(set(shot.stdout[::97])) > 3:  # background alone is uniform
            return
        assert time.monotonic() < deadline, "window never drew anything"
        time.sleep(0.3)


# --- Known upstream defects. When one is fixed (here or upstream) the strict xfail fails: then update docs/UPSTREAM.md. ---

@pytest.mark.xfail(strict=True, reason="upstream: SIGTERM is swallowed (docs/UPSTREAM.md, U1)")
def test_sigterm_exits(tracker):
    proc = tracker.start(variant="release")
    time.sleep(2)
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        pytest.fail("still running after SIGTERM")


@pytest.mark.xfail(strict=True, reason="upstream: truncated modules are read out of bounds (docs/UPSTREAM.md, U2)")
def test_truncated_module_is_memory_safe(tracker):
    module = square_wave_module()
    module.order = [0, 20]
    (tracker.cwd / "trunc.mod").write_bytes(module.to_bytes()[:3000])
    proc = tracker.start("trunc.mod")
    try:
        output, _ = proc.communicate(timeout=4)
    except subprocess.TimeoutExpired:
        proc.kill()
        output, _ = proc.communicate(timeout=10)
    assert_clean(output)
