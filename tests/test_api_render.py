"""M7: rendering through the raw API."""
import array
import base64
import os
import signal
import time
import wave
from itertools import pairwise

import pytest
from apiclient import ApiError
from modfile import PERIODS, Module, square_wave_module

NOTE = (PERIODS[24], 1, 0, 0)  # 518 Hz


def load(tracker, api, patterns, order=(0,)):
    path = tracker.files / "in.mod"
    path.write_bytes(Module(order=list(order), patterns=patterns, samples=square_wave_module().samples).to_bytes())
    api("load_module", path=str(path), discard_unsaved=True)


def wait(api, limit: float = 30) -> dict:
    deadline = time.monotonic() + limit
    while (status := api("get_render_status"))["state"] == "running":
        assert time.monotonic() < deadline, status
        time.sleep(0.01)
    return status


def fails(api, code: str, method: str, **params) -> ApiError:
    with pytest.raises(ApiError) as error:
        api(method, **params)
    assert error.value.code == code, error.value
    return error.value


def left(path) -> tuple[array.array, int]:
    with wave.open(str(path)) as file:
        return array.array("h", file.readframes(file.getnframes()))[::2], file.getframerate()


def pitch(samples, rate) -> float:
    return sum(a < 0 <= b for a, b in pairwise(samples)) * rate / len(samples)


def test_render_is_repeatable(tracker):
    api = tracker.start_api()
    assert api("get_render_status") == {"state": "idle"}
    load(tracker, api, {0: {(0, 0): NOTE}, 1: {(0, 0): (PERIODS[12], 1, 0, 0), (32, 2): NOTE}}, [0, 1])
    before = api("get_song_info"), api("get_playback_state")
    for name in ("first.wav", "a.wav", "b.wav"):
        assert api("start_render", path=str(tracker.files / name))["state"] == "running"
        status = wait(api)
        assert (status["state"], status["path"]) == ("done", str(tracker.files / name))
        assert abs(status["seconds"] - 15.36) < 0.05
    assert (tracker.files / "a.wav").read_bytes() == (tracker.files / "b.wav").read_bytes()
    # in upstream's emulated sound chip, the first note ever on a channel starts a fraction of a sample off
    first, second = left(tracker.files / "first.wav")[0], left(tracker.files / "a.wav")[0]
    assert len(first) == len(second) and sum(x != y for x, y in zip(first, second, strict=True)) < 0.01 * len(first)
    samples, rate = left(tracker.files / "a.wav")
    assert abs(pitch(samples[rate:2 * rate], rate) - 518) <= 3
    after = api("get_song_info"), api("get_playback_state")
    for state in (before[1], after[1]):
        state.pop("seconds")  # the elapsed time on screen, which a render also advances
    assert after == before
    api("start_render", path=str(tracker.files / "c.wav"), loops=1, fade_seconds=5)
    assert abs(wait(api)["seconds"] - 30.72) < 0.1
    samples, rate = left(tracker.files / "c.wav")
    assert max(samples[-rate // 10:]) < 0.1 * max(samples[:rate])
    assert sorted(os.listdir(tracker.files)) == ["a.wav", "b.wav", "c.wav", "first.wav", "in.mod"]
    tracker.assert_healthy()


def test_refusals(tracker):
    api = tracker.start_api()
    path = str(tracker.files / "x.wav")
    (tracker.files / "x.wav").write_bytes(b"old")
    fails(api, "EXISTS", "start_render", path=path)
    fails(api, "FORBIDDEN", "start_render", path="/etc/x.wav")
    fails(api, "INVALID", "start_render", path=str(tracker.files / "x.mod"))
    for bad in ({"loops": 51}, {"fade_seconds": 61}, {"max_seconds": 0}, {"max_seconds": 3601}, {"loops": 0.5}):
        fails(api, "INVALID", "start_render", path=path, overwrite=True, **bad)
    api("play", mode="song")
    fails(api, "BUSY", "start_render", path=path, overwrite=True)
    api("stop")
    # upstream defect U3: writes outside its table
    load(tracker, api, {0: {(5, 0): (0, 0, 11, 253), (5, 3): (0, 0, 14, 0x62)}})
    fails(api, "UNSUPPORTED", "start_render", path=path, overwrite=True)
    assert (tracker.files / "x.wav").read_bytes() == b"old"
    # the same effects within range are fine
    load(tracker, api, {0: {(5, 0): (0, 0, 11, 1), (5, 3): (0, 0, 14, 0x62)}, 1: {}}, [0, 1])
    api("start_render", path=path, overwrite=True, max_seconds=60)
    wait(api)
    tracker.assert_healthy()


def test_too_long(tracker):
    api = tracker.start_api()
    load(tracker, api, {0: {(0, 0): (PERIODS[0], 1, 15, 31), (1, 1): (0, 0, 15, 32)}}, [0] * 128)
    api("start_render", path=str(tracker.files / "long.wav"), max_seconds=20)
    status = wait(api)
    assert status["state"] == "failed" and "max_seconds" in status["message"]
    assert os.listdir(tracker.files) == ["in.mod"]
    assert api("get_playback_state")["busy"] is None


def test_cancel_leaves_a_working_tracker(tracker):
    """Upstream defect U4: after a cancelled render the sound played at the wrong pitch behind a dialog."""
    api = tracker.start_api(variant="release", SDL_AUDIODRIVER="disk", SDL_DISKAUDIOFILE="out.raw")
    load(tracker, api, {0: {(0, 0): NOTE, (0, 1): (0, 0, 15, 31)}}, [0] * 128)
    for _ in range(20):
        api("start_render", path=str(tracker.files / "x.wav"), loops=50, max_seconds=3600)
        assert api("get_playback_state")["busy"] == "rendering"
        fails(api, "BUSY", "apply_edits", ops=[{"op": "title", "title": "x"}])
        api("cancel_render")
        assert wait(api)["state"] == "cancelled"
        assert api("get_playback_state")["busy"] is None
    assert os.listdir(tracker.files) == ["in.mod"]
    raw = tracker.cwd / "out.raw"
    api("play", mode="song")
    time.sleep(0.3)
    start = raw.stat().st_size // 4 * 4
    while raw.stat().st_size < start + 48000 * 4:
        time.sleep(0.05)
    with raw.open("rb") as file:
        file.seek(start)
        heard = array.array("h", file.read(48000 * 4))[::2]
    assert abs(pitch(heard, 48000) - 518) <= 4
    api("stop")
    api("apply_edits", ops=[{"op": "order", "order": [0]}])
    api("start_render", path=str(tracker.files / "y.wav"))
    assert wait(api)["state"] == "done", "a render after a cancelled one must be complete"


def test_human_cancels(tracker):
    api = tracker.start_gui()
    before = tracker.screenshot()
    load(tracker, api, {0: {(0, 0): (PERIODS[0], 1, 15, 31), (1, 1): (0, 0, 15, 32)}}, [0] * 128)
    end = time.monotonic() + 5
    while tracker.screenshot() == before:  # until the song has been drawn
        assert time.monotonic() < end
    api("start_render", path=str(tracker.files / "x.wav"), loops=50, max_seconds=3600)
    tracker.keys.click_in_tracker(220, 88)
    assert wait(api, 10)["state"] == "cancelled"
    time.sleep(0.2)
    assert api("get_playback_state")["busy"] is None
    assert api("apply_edits", ops=[{"op": "title", "title": "x"}])["changed"]


def test_samples_changed_by_effects_are_restored(tracker):
    """EFx rewrites the sample while it plays. A render must not leave that in the song."""
    api = tracker.start_api()
    load(tracker, api, {0: {(0, 0): (PERIODS[24], 1, 14, 0xFF), (1, 0): (0, 0, 15, 0)}})
    data = api("get_sample_data", sample=1)["data"]
    etag = api("get_song_info")["song_etag"]
    api("start_render", path=str(tracker.files / "a.wav"))
    status = wait(api)
    assert status["state"] == "done" and status["seconds"] > 7, "F00 does not end a render"
    assert api("get_sample_data", sample=1)["data"] == data and api("get_song_info")["song_etag"] == etag
    assert api("get_song_info")["modified"] is False
    assert len(set(base64.b64decode(data))) == 2
    api("start_render", path=str(tracker.files / "b.wav"))
    wait(api)
    assert (tracker.files / "a.wav").read_bytes() == (tracker.files / "b.wav").read_bytes()


def test_quit_while_rendering(tracker):
    api = tracker.start_api()
    load(tracker, api, {0: {(0, 0): (PERIODS[0], 1, 15, 31), (1, 1): (0, 0, 15, 32)}}, [0] * 128)
    api("start_render", path=str(tracker.files / "x.wav"), loops=50, max_seconds=3600)
    tracker.proc.send_signal(signal.SIGINT)
    assert tracker.proc.wait(timeout=20) == 0
    assert os.listdir(tracker.files) == ["in.mod"], "no temporary file may be left"


def test_quit_question_during_a_render(tracker):
    """The clean-up after the aborted render used to remove the question, which then still waited for a key."""
    api = tracker.start_gui()
    load(tracker, api, {0: {(0, 0): (PERIODS[0], 1, 15, 31), (1, 1): (0, 0, 15, 32)}}, [0] * 128)
    api("apply_edits", ops=[{"op": "title", "title": "unsaved"}])
    tracker.proc.send_signal(signal.SIGINT)
    time.sleep(0.5)
    dialog = "208x78+512+247"  # the scopes behind it may differ
    question = tracker.screenshot(dialog)
    tracker.keys.press("n")
    time.sleep(0.3)
    assert tracker.screenshot(dialog) != question
    api("start_render", path=str(tracker.files / "x.wav"), loops=50, max_seconds=3600)
    tracker.proc.send_signal(signal.SIGINT)
    time.sleep(0.8)
    assert api("get_playback_state")["busy"] == "dialog"
    assert tracker.screenshot(dialog) == question, "the question must be on the screen"
    fails(api, "BUSY", "new_song", discard_unsaved=True)
    tracker.keys.press("n")
    time.sleep(0.3)
    assert api("get_render_status")["state"] == "cancelled" and api("get_playback_state")["busy"] is None
    assert api("get_song_info")["title"] == "unsaved"
    api("start_render", path=str(tracker.files / "y.wav"), max_seconds=1)
    assert wait(api)["state"] == "failed", "the song is longer than a second"
    tracker.assert_healthy()


@pytest.mark.parametrize("delay", [0, 0.001, 0.002, 0.004, 0.01])
def test_quit_just_after_a_short_render(tracker, delay):
    """Upstream defect U11: waited forever for a render that had already finished."""
    api = tracker.start_api(variant="release")
    load(tracker, api, {0: {(0, 0): (PERIODS[0], 1, 15, 1), (0, 1): (0, 0, 11, 0)}})
    api("start_render", path=str(tracker.files / "x.wav"))
    time.sleep(delay)
    tracker.proc.send_signal(signal.SIGINT)
    assert tracker.proc.wait(timeout=5) == 0
    assert set(os.listdir(tracker.files)) <= {"in.mod", "x.wav"}


@pytest.mark.parametrize("fade", [0, 3])
def test_file_deleted_during_a_render(tracker, fade):
    """Upstream defect U12: with a fade-out, the thread used a file that it had failed to open."""
    api = tracker.start_api()
    load(tracker, api, {0: {(0, 0): NOTE, (0, 1): (0, 0, 15, 31)}}, [0] * 12)
    api("start_render", path=str(tracker.files / "x.wav"), fade_seconds=fade)
    for path in tracker.files.glob(".pt2-mcp-*"):
        path.unlink()
        break
    else:
        raise AssertionError("the render was over too soon for this test")
    status = wait(api)
    assert status["state"] == "failed" and "deleted" in status["message"]
    assert api("get_playback_state")["busy"] is None and os.listdir(tracker.files) == ["in.mod"]
    api("start_render", path=str(tracker.files / "y.wav"), fade_seconds=fade)
    assert wait(api)["state"] == "done"
    tracker.assert_healthy()
