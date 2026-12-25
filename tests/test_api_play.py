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


# ---- editing while the song plays ----

def cells(pattern: int, *rows: list) -> dict:
    return {"op": "cells", "pattern": pattern, "cells": list(rows)}


def recorded(tracker, start: int = 0) -> array.array:
    """The left channel of what the sound card has received since `start` (a size from bytes_written)."""
    data = (tracker.cwd / "out.raw").read_bytes()[start:]
    return array.array("h", data[:len(data) // 4 * 4])[0::2]


def bytes_written(tracker) -> int:
    return (tracker.cwd / "out.raw").stat().st_size // 4 * 4


def disk_audio(tracker):
    return tracker.start_api(variant="release", SDL_AUDIODRIVER="disk", SDL_DISKAUDIOFILE="out.raw")


def test_edits_do_not_break_the_sound(tracker):
    """One long tone. Each request silences every row and then restores it, 128 times over: a replayer that got in
    between, without the audio lock, would play a silent row. Any gap or click changes the length of a cycle."""
    module = square_wave_module()
    module.patterns = {0: {(row, 0): (PERIODS[24] if row == 0 else 0, 1 if row == 0 else 0, 12, 64) for row in range(64)},
                       1: {(row, 0): (0, 0, 12, 64) for row in range(64)}}
    module.order = [0] + [1] * 100
    (tracker.files / "s.mod").write_bytes(module.to_bytes())
    api = disk_audio(tracker)
    api("load_module", path=str(tracker.files / "s.mod"))
    api("set_tempo", tempo=255, speed=1)  # a row lasts 10 ms
    api("play", mode="song")
    time.sleep(0.3)
    start = bytes_written(tracker)
    batch = [cells(1, *([row, 1, None, None, None, volume] for row in range(64))) for _ in range(128) for volume in (0, 64)]
    end = time.monotonic() + 4
    count = 0
    while time.monotonic() < end:
        assert api("apply_edits", ops=batch) == {"changed": False}
        api("apply_edits", ops=[{"op": "title", "title": str(count)}, {"op": "sample", "sample": 1, "volume": 60 + count % 4}])
        count += 1
    api("undo")
    wave = recorded(tracker, start)
    assert api("get_playback_state")["playing"] and count > 10 and len(wave) > 48000
    rising = [i for i, (a, b) in enumerate(pairwise(wave)) if a < 0 <= b]
    lengths = {b - a for a, b in pairwise(rising)}
    assert lengths <= {92, 93}, f"cycles of {sorted(lengths)} frames"


def test_edits_are_heard_while_playing(tracker):
    api = disk_audio(tracker)
    api("load_module", path=song(tracker))
    api("set_tempo", tempo=255, speed=1)  # a pattern lasts 0.63 seconds
    api("play", mode="pattern", pattern=0)
    assert abs(heard(tracker, api)[0] - 518) <= 4
    api("apply_edits", ops=[cells(0, [0, 1, PERIODS[12], None, None, None])])
    time.sleep(0.8)
    assert abs(heard(tracker, api)[0] - 259) <= 4
    api("undo")
    time.sleep(0.8)
    assert abs(heard(tracker, api)[0] - 518) <= 4
    api("apply_edits", ops=[{"op": "order", "order": [0]}])
    api("play", mode="song")
    api("apply_edits", ops=[{"op": "order", "order": [1]}])
    time.sleep(0.8)
    assert api("get_playback_state")["pattern"] == 1
    assert abs(heard(tracker, api)[0] - 259) <= 4


def test_changed_loop_is_heard_at_once(tracker):
    """In a sample that is not the selected one, and for a note that nothing triggers again."""
    module = square_wave_module()
    module.samples = [*module.samples, *module.samples]
    module.patterns = {0: {(0, 0): (PERIODS[24], 2, 0, 0)}, 1: {}}
    module.order = [0] + [1] * 100
    (tracker.files / "s.mod").write_bytes(module.to_bytes())
    api = disk_audio(tracker)
    api("load_module", path=str(tracker.files / "s.mod"))
    api("play", mode="song")
    assert abs(heard(tracker, api)[0] - 518) <= 4
    api("apply_edits", ops=[{"op": "sample", "sample": 2, "loop_start": 0, "loop_length": 2}])
    assert heard(tracker, api)[0] == 0
    api("undo")
    assert abs(heard(tracker, api)[0] - 518) <= 4
    api("apply_edits", ops=[{"op": "sample", "sample": 2, "loop_start": 32, "loop_length": 32}])
    assert abs(heard(tracker, api)[0] - 518) <= 4
    assert api("get_playback_state")["playing"]


def test_any_edit_while_playing(tracker):
    """Memory errors are found by ASan; the song must go on whatever is changed under it."""
    api = tracker.start_api()
    api("load_module", path=song(tracker))
    checkpoint = api("create_checkpoint", label="start")["id"]
    api("set_tempo", tempo=255, speed=1)
    api("play", mode="song", position=3)
    for i in range(60):
        api("apply_edits", ops=[{"op": "order", "order": [i % 3] * (1 + i * 7 % 128)},
                                cells(i % 3, [i, 1 + i % 4, PERIODS[i % 36], 1, [9, 14, 0][i % 3], [255, 0x91, 0][i % 3]]),
                                {"op": "sample", "sample": 1, "loop_start": 126 - i // 2 * 2, "loop_length": 2}])
        if i % 5 == 4:
            api("undo")
        if i % 20 == 10:
            api("set_position", position=0)
            api("restore_checkpoint", id=checkpoint)
        assert api("get_playback_state")["playing"]
    api("stop")
    tracker.assert_healthy()
