"""M5: playback control through the raw API, including what is actually heard."""
import array
import time
from itertools import pairwise

import pytest
from apiclient import ApiError
from modfile import PERIODS, Module, square_wave_module


def song(tracker) -> str:
    """Pattern 0 plays C-3 (518 Hz), pattern 1 C-2 (259 Hz) on channel 1 and G-2 on channel 2. Rows retrigger nothing."""
    module = Module(order=[0, 1, 1], patterns={0: {(0, 0): (PERIODS[24], 1, 0, 0)}, 1: {(0, 0): (PERIODS[12], 1, 0, 0)},
                                               2: {(0, 1): (PERIODS[19], 1, 0, 0)}}, samples=square_wave_module().samples)
    module.order += [2]
    (tracker.files / "s.mod").write_bytes(module.to_bytes())
    return str(tracker.files / "s.mod")


def fails(api, code: str, method: str, **params) -> ApiError:
    with pytest.raises(ApiError) as error:
        api(method, **params)
    assert error.value.code == code, error.value
    return error.value


def test_control(tracker):
    api = tracker.start_api()
    api("load_module", path=song(tracker))
    state = api("play", mode="song", position=1)
    assert state["playing"] and (state["mode"], state["play_mode"], state["position"], state["pattern"]) == ("play", "song", 1, 1)
    time.sleep(0.4)
    assert api("get_playback_state")["row"] > 0
    assert api("set_position", position=3, row=10)["pattern"] == 2
    fails(api, "INVALID", "set_position", pattern=1)
    state = api("stop")
    assert (state["playing"], state["mode"]) == (False, "idle")
    row = api("get_playback_state")["row"]
    time.sleep(0.3)
    assert api("get_playback_state")["row"] == row
    state = api("play", mode="pattern", pattern=1, row=60)
    assert (state["play_mode"], state["pattern"]) == ("pattern", 1)
    time.sleep(1)
    state = api("get_playback_state")
    assert state["playing"] and state["pattern"] == 1, "pattern mode repeats the pattern"
    state = api("set_tempo", tempo=200, speed=3)
    assert (state["tempo"], state["speed"]) == (200, 3)
    assert api("set_mutes", muted=[True, False, True, False])["muted"] == [True, False, True, False]
    api("stop")
    assert api("set_position", position=0)["pattern"] == 0
    assert api("set_position", pattern=42)["pattern"] == 42
    assert api("get_song_info")["modified"] is False, "playback settings are not part of the song"
    for method, params in [("play", {}), ("play", {"mode": "x"}), ("play", {"mode": "song", "position": 4}), ("play", {"mode": "song", "pattern": 1}),
                           ("play", {"mode": "pattern", "position": 1}), ("play", {"mode": "song", "row": 64}), ("set_position", {}),
                           ("set_mutes", {"muted": [True]}), ("set_mutes", {"muted": [1, 0, 0, 0]}), ("set_tempo", {}), ("set_tempo", {"tempo": 31}),
                           ("set_tempo", {"speed": 0})]:
        fails(api, "INVALID", method, **params)
    for _ in range(50):
        api("play", mode="song")
        api("stop")
    tracker.assert_healthy()


def heard(tracker, api, seconds: float = 0.6) -> list[int]:
    """Frequency in the left and right channel of what the sound card receives now."""
    raw = tracker.cwd / "out.raw"
    time.sleep(0.25)
    start = raw.stat().st_size // 4 * 4
    size = int(48000 * seconds) * 4
    deadline = time.monotonic() + 10
    while raw.stat().st_size < start + size:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    with raw.open("rb") as file:
        file.seek(start)
        samples = array.array("h", file.read(size))
    result = []
    for side in (0, 1):
        values = samples[side::2]
        result.append(0 if max(values) < 500 else round(sum(a < 0 <= b for a, b in pairwise(values)) / seconds))
    return result


def test_what_is_heard(tracker):
    api = tracker.start_api(variant="release", SDL_AUDIODRIVER="disk", SDL_DISKAUDIOFILE="out.raw")
    api("load_module", path=song(tracker))
    assert heard(tracker, api) == [0, 0]
    api("play", mode="song")
    assert abs(heard(tracker, api)[0] - 518) <= 4
    api("play", mode="pattern", pattern=1)
    assert abs(heard(tracker, api)[0] - 259) <= 4
    api("set_mutes", muted=[True, False, False, False])
    api("play", mode="pattern", pattern=1)
    assert heard(tracker, api) == [0, 0]
    api("set_mutes", muted=[False] * 4)
    api("play", mode="pattern", pattern=1)
    assert abs(heard(tracker, api)[0] - 259) <= 4
    api("stop")
    assert heard(tracker, api) == [0, 0]


def test_human_recording_is_not_interrupted(tracker):
    api = tracker.start_gui()
    tracker.keys.click_in_tracker(150, 38)  # RECORD button
    end = time.monotonic() + 5
    while api("get_playback_state")["mode"] != "record" and time.monotonic() < end:
        time.sleep(0.02)
    assert api("get_playback_state")["mode"] == "record"
    for method, params in [("stop", {}), ("play", {"mode": "song"}), ("set_position", {"position": 0})]:
        assert fails(api, "BUSY", method, **params).data["reason"] == "recording"
    assert fails(api, "BUSY", "apply_edits", ops=[{"op": "title", "title": "x"}]).data["reason"] == "recording"
    assert api("stop", force=True)["mode"] == "idle"


def test_stop_leaves_edit_mode_alone(tracker):
    api = tracker.start_gui()
    tracker.keys.press("space")
    assert api("stop")["mode"] == "edit"


def test_setting_the_speed_does_not_hold_the_row(tracker):
    """Upstream's modSetSpeed() starts the row's ticks again: repeated calls would keep the song from moving on."""
    api = tracker.start_api()
    api("set_tempo", tempo=32, speed=6)  # a row lasts 0.47 seconds
    api("play", mode="song")
    end = time.monotonic() + 2
    while time.monotonic() < end:
        api("set_tempo", speed=6)
        time.sleep(0.02)
    assert api("get_playback_state")["row"] >= 3
