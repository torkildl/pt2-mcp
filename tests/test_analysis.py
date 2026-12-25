"""M7: analysis, on synthetic music and sound where the right answer is known."""
import array
import math
import random
import time
import wave

import pytest
from apiclient import ApiError
from mcpclient import Mcp, ToolFailed
from modfile import PERIODS, Module, Sample, square_wave_module
from pt2_mcp import analysis, synth

RATE = analysis.C2_RATE


def signed(data: bytes) -> list[int]:
    return array.array("b", data).tolist()


def grid(cells: dict) -> list[list[int]]:
    result = [[0, 0, 0, 0] for _ in range(256)]
    for (row, channel), cell in cells.items():
        result[row * 4 + channel] = list(cell)
    return result


@pytest.mark.parametrize("hertz", [60, 130.8, 261.6, 440, 1000, 2000])
def test_pitch_of_tones(hertz):
    harmonics = [k for k in (1, 2, 3) if k * hertz < RATE / 2]
    rich = [round(sum(60 / k * math.sin(2 * math.pi * k * hertz * i / RATE) for k in harmonics)) for i in range(8000)]
    found = analysis.sample_pitch(rich)
    assert found and abs(1200 * math.log2(found * RATE / hertz)) < 25


def test_pitch_of_loops_and_drums():
    for shape in synth.CYCLES:
        for length in (16, 32, 64, 256):
            found = analysis.sample_pitch(signed(synth.looped_wave(shape, length)), (0, length))
            assert found and abs(found * length - 1) < 0.01, (shape, length)
    for kind in synth.NOISES:
        assert analysis.sample_pitch(signed(synth.percussion(kind))) is None, kind
    assert analysis.sample_pitch([0] * 5000) is None and analysis.sample_pitch([5, 5], (0, 2)) is None
    chord = [round(sum(30 * math.sin(2 * math.pi * f * i / RATE) for f in (261.6, 329.6, 392))) for i in range(8000)]
    assert analysis.describe_pitch(analysis.sample_pitch(chord) * RATE).startswith("C2"), "a major chord repeats at its root, far below"
    assert analysis.describe_pitch(440) == "A4 +0 cents"


def test_key():
    scale = [0, 2, 4, 5, 7, 9, 11]
    for tonic in range(12):
        weights = [0.0] * 12
        for step, weight in zip(scale, (5, 2, 3, 2, 4, 2, 1), strict=True):
            weights[(tonic + step) % 12] = weight
        found = analysis.estimate_key(weights)
        assert found["key"] == analysis.PITCH_CLASSES[tonic] + " major" and found["confidence"] != "low"
    minor = [5, 0, 2, 3, 0, 2, 0, 4, 1.5, 0, 1.5, 0]
    assert analysis.estimate_key(minor)["key"] == "C minor"
    assert analysis.estimate_key([1.0] * 12)["key"] is None and analysis.estimate_key([0.0] * 12)["key"] is None
    assert analysis.estimate_key([1.0] + [0.0] * 11)["confidence"] == "low"


def test_pattern_report():
    cells = grid({(row, 0): (428, 1, 0, 0) for row in range(0, 64, 4)} | {(row, 2): (339, 2, 12, 32) for row in range(0, 64, 8)})
    report = analysis.pattern_report(cells)
    assert report["notes"] == 24 and report["note_names_percent"] == {"C": 67, "E": 33}
    assert report["samples"] == {"1": 16, "2": 8} and report["effects"] == {"Cxx": 8}
    assert report["channels"][0]["rhythm"] == "x..." * 16 and report["channels"][2]["range"] == ["E-2", "E-2"]
    assert (report["note_grid_rows"], report["repeats_every_rows"], report["rows_with_notes"]) == (4, 8, 16)
    assert analysis.pattern_report(grid({}))["empty"] is True


def test_song_report():
    tone = analysis.Instrument(32, 64, True, 1 / 32)
    drum = analysis.Instrument(829, 64, False, None)  # 0.1 seconds at C-2
    patterns = {0: grid({(0, 0): (428, 1, 0, 0), (32, 0): (0, 0, 12, 0), (0, 3): (428, 2, 0, 0)}), 1: grid({(0, 0): (428, 1, 0, 0)}),
                2: grid({(0, 0): (428, 1, 0, 0)}), 5: grid({(9, 0): (428, 1, 0, 0)})}
    report = analysis.song_report([0, 1, 2], patterns, {1: tone, 2: drum, 3: tone})
    assert report["seconds"] == 23.0 and report["ending"] == "loops"
    assert report["identical_patterns"] == [[1, 2]] and report["patterns_never_played"] == [5] and report["samples_never_played"] == [3]
    assert [c["sounding_percent"] for c in report["channels"]] == [83, 0, 0, 0]
    assert report["channels"][3]["samples_percent"] == {"2": 100}
    assert report["pitch_classes_percent"] == {"C": 100}


def alone(cells: dict, row: int, command: int, param: int) -> None:
    for channel in range(4):
        cells.pop((row, channel), None)
    cells[row, 0] = (0, 0, command, param)


def random_flow(seed: int) -> Module:
    """Modules with jumps, breaks, loops, delays and tempo changes. The combinations that only replayer quirks decide are
    avoided: at most one of the flow effects in a row, and pattern loops only in channel 1."""
    rng = random.Random(seed)
    patterns = {n: {(0, 0): (PERIODS[12], 1, 0, 0)} for n in range(4)}
    for cells in patterns.values():
        for row in rng.sample(range(1, 60), 5):
            cells[row, rng.randrange(1, 4)] = (0, 0, *rng.choice([(15, rng.randint(1, 9)), (15, rng.randint(60, 255)), (14, 0xE0 + rng.randrange(6))]))
        if rng.random() < 0.6:
            start = rng.randrange(1, 40)
            alone(cells, start, 14, 0x60)
            alone(cells, start + rng.randrange(1, 10), 14, 0x60 + rng.randrange(1, 5))
        if rng.random() < 0.6:
            alone(cells, rng.randrange(50, 64), *rng.choice([(13, rng.randrange(0x40)), (11, rng.randrange(6))]))
    return Module(order=[rng.randrange(4) for _ in range(6)], patterns=patterns, samples=square_wave_module().samples)


def test_duration_agrees_with_the_renderer(tracker):
    """The tracker's own renderer must take exactly as long."""
    api = tracker.start_api(variant="release")
    for seed in range(25):
        module = random_flow(seed)
        path = tracker.files / f"{seed}.mod"
        path.write_bytes(module.to_bytes())
        api("load_module", path=str(path), discard_unsaved=True)
        order = api("get_song_info")["order"]
        patterns = {p["pattern"]: p["cells"] for p in api("get_pattern", patterns=[0, 1, 2, 3])["patterns"]}
        steps, _ = analysis.walk(order, patterns)
        api("start_render", path=str(path.with_suffix(".wav")), max_seconds=3600)
        while (status := api("get_render_status"))["state"] == "running":
            time.sleep(0.005)
        assert status["state"] == "done"
        assert steps[-1].start + steps[-1].seconds == pytest.approx(status["seconds"], abs=0.004), seed


def rendered(tracker, api, module: Module, seconds: int = 60) -> tuple[dict, str, list, dict]:
    path = tracker.files / "in.mod"
    path.write_bytes(module.to_bytes())
    api("load_module", path=str(path), discard_unsaved=True)
    order = api("get_song_info")["order"]
    numbers = sorted(set(order))
    patterns = {p["pattern"]: p["cells"] for p in api("get_pattern", patterns=numbers)["patterns"]}
    try:
        status = api("start_render", path=str(tracker.files / "out.wav"), overwrite=True, max_seconds=seconds)
    except ApiError as error:
        assert error.code == "UNSUPPORTED"
        status = {"state": "refused"}
    while status["state"] == "running":
        time.sleep(0.005)
        status = api("get_render_status")
    return status, str(tracker.files / "out.wav"), order, patterns


@pytest.mark.parametrize("cells", [
    {(5, 0): (0, 0, 13, 0), (5, 1): (0, 0, 14, 0xE1)}, {(5, 1): (0, 0, 13, 0), (5, 0): (0, 0, 14, 0xE1)},
    {(5, 0): (0, 0, 13, 0x63), (5, 1): (0, 0, 14, 0xE1)}, {(5, 0): (0, 0, 13, 0x32), (5, 1): (0, 0, 14, 0xE3)},
    {(5, 0): (0, 0, 11, 1), (5, 1): (0, 0, 14, 0xE2)}, {(2, 0): (0, 0, 14, 0x60), (5, 0): (0, 0, 14, 0x62), (5, 1): (0, 0, 14, 0xE1)},
])
def test_delay_with_a_jump_in_the_same_row(tracker, cells):
    api = tracker.start_api(variant="release")
    status, _, order, patterns = rendered(tracker, api, Module(order=[0, 1], patterns={0: cells, 1: {}}, samples=square_wave_module().samples))
    steps, _ = analysis.walk(order, patterns)
    seconds = steps[-1].start + steps[-1].seconds
    if status["state"] == "done":
        assert seconds == pytest.approx(status["seconds"], abs=0.004)
    else:
        assert status["state"] == "failed" and seconds > 60


@pytest.mark.parametrize("part", range(4))
def test_any_combination_of_flow_effects(tracker, part):
    api = tracker.start_api(variant="release")
    outcomes = []
    for seed in range(15):
        rng = random.Random(1000 * part + seed)
        patterns = {n: {(rng.randrange(64), rng.randrange(4)): (0, 0, *rng.choice([
            (11, rng.randrange(1, 6)), (13, rng.randrange(256)), (14, 0x60), (14, 0x60 + rng.randrange(4)), (14, 0xE0 + rng.randrange(4)),
            (15, rng.randrange(1, 8)), (15, rng.randrange(90, 255))])) for _ in range(rng.choice([4, 12, 40]))} for n in range(3)}
        module = Module(order=[rng.randrange(3) for _ in range(5)], patterns=patterns, samples=square_wave_module().samples)
        status, _, order, patterns = rendered(tracker, api, module)
        steps, _ = analysis.walk(order, patterns)
        seconds = steps[-1].start + steps[-1].seconds
        outcomes.append(status["state"])
        if status["state"] == "done":
            assert seconds == pytest.approx(status["seconds"], abs=0.004), seed
        else:
            assert seconds > 60, (seed, status)
    assert outcomes.count("done") >= 8, outcomes


def heard_percent(path: str) -> float:
    """Full volume gives about 6000. After a cut, the filter of the emulated Amiga leaves a tail that dies away quickly."""
    with wave.open(path) as file:
        rate, data = file.getframerate(), array.array("h", file.readframes(file.getnframes()))[::2]
    size = rate // 200
    blocks = [max(map(abs, data[i:i + size])) > 1000 for i in range(0, len(data) - size, size)]
    return 100 * sum(blocks) / len(blocks)


TONE = (428, 1, 0, 0)


@pytest.mark.parametrize(("cells", "speed"), [
    ({(0, 0): TONE}, 6), ({(0, 0): (428, 1, 14, 0xC1)}, 6), ({(0, 0): (428, 1, 3, 5)}, 6), ({(0, 0): (428, 1, 14, 0xD8)}, 6),
    ({(0, 0): (428, 1, 10, 0x0F)}, 1), ({(0, 0): (428, 1, 10, 0x04), (1, 0): (0, 0, 10, 4), (2, 0): (0, 0, 10, 4)}, 9),
    ({(0, 0): (428, 2, 0, 0)}, 6), ({(0, 0): (428, 2, 9, 0x20)}, 6), ({(0, 0): (428, 2, 9, 0xF0)}, 6),
    ({(0, 0): TONE, (8, 0): (0, 5, 12, 64)}, 6), ({(0, 0): TONE, (32, 0): (0, 0, 12, 0)}, 6), ({(0, 0): TONE, (32, 0): (428, 1, 14, 0xD8)}, 6),
    ({(16, 0): (428, 1, 14, 0xD5), (20, 0): (0, 0, 14, 0xC0)}, 31), ({(r, 0): (428, 1, 14, 0xC3) for r in range(0, 64, 2)}, 6),
])
def test_activity_agrees_with_what_is_heard(tracker, cells, speed):
    api = tracker.start_api(variant="release")
    rng = random.Random(1)
    noise = bytes(rng.choice((60, 196)) for _ in range(16000))
    samples = [*square_wave_module().samples, Sample("long", noise)]
    module = Module(patterns={0: {**cells, (0, 3): (0, 0, 15, speed)}}, samples=samples)
    status, path, order, patterns = rendered(tracker, api, module, 600)
    assert status["state"] == "done"
    instruments = {1: analysis.Instrument(128, 64, True, 1 / 32), 2: analysis.Instrument(16000, 64, False, None)}
    found = analysis.song_report(order, patterns, instruments)["channels"][0]["sounding_percent"]
    assert found == pytest.approx(heard_percent(path), abs=3)


def test_reports_survive_any_module():
    for seed in range(60):
        rng = random.Random(seed)
        patterns = {n: [[rng.choice([0, 0, 113, 428, 856, 4095, 1]), rng.randrange(32), rng.randrange(16), rng.randrange(256)] if rng.random() < 0.3
                        else [0, 0, 0, 0] for _ in range(256)] for n in range(3)}
        instruments = {n: analysis.Instrument(rng.choice([2, 5000]), rng.randrange(65), rng.random() < 0.5, rng.choice([None, 0.03]), rng.randrange(-8, 8))
                       for n in rng.sample(range(1, 32), 10)}
        order = [rng.randrange(5) for _ in range(rng.choice([1, 9]))]
        report = analysis.song_report(order, patterns, instruments)
        assert all(0 <= channel["sounding_percent"] <= 100 for channel in report["channels"])
        steps, _ = analysis.walk(order, patterns)
        analysis.silent_notes(steps, patterns, instruments)


def test_finetune_changes_the_pitch():
    cells = {0: grid({(0, 0): (428, 1, 0, 0)})}
    low, normal = (analysis.song_report([0], cells, {1: analysis.Instrument(32, 64, True, 1 / 32, finetune)}) for finetune in (-8, 0))
    assert list(normal["pitch_classes_percent"]) == ["C"] and list(low["pitch_classes_percent"]) == ["B"]
    wave_data = synth.looped_wave("sine")
    assert analysis.sample_report(wave_data, (0, 32))["pitch"]["note_at_C-2"].startswith("C4")
    assert analysis.sample_report(wave_data, (0, 32), -8)["pitch"]["note_at_C-2"].startswith("B3")


def write_wav(path, left, right, rate=48000):
    with wave.open(str(path), "wb") as file:
        file.setparams((2, 2, rate, 0, "NONE", ""))
        file.writeframes(array.array("h", [v for pair in zip(left, right, strict=True) for v in pair]).tobytes())


def test_wav_report(tmp_path):
    path = tmp_path / "a.wav"
    tone = [round(16384 * math.sin(2 * math.pi * 100 * i / 48000)) for i in range(48000)]
    write_wav(path, [0] * 24000 + tone, [0] * 24000 + tone)
    report = analysis.wav_report(str(path))
    assert (report["seconds"], report["peak_db"], report["clipped_values"], report["silent"]) == (1.5, -6.0, 0, False)
    assert report["silence_at_start_seconds"] == 0.5 and report["silence_at_end_seconds"] == 0 and report["stereo_correlation"] == 1
    assert report["rms_db"] == pytest.approx(-9.03 - 1.76, abs=0.1)
    assert report["loudness_curve_db"][0] is None and report["loudness_curve_db"][-1] == pytest.approx(-9, abs=0.1)
    write_wav(path, [max(-32768, min(32767, 4 * v)) for v in tone], [-v for v in tone])
    report = analysis.wav_report(str(path))
    assert report["peak_db"] == 0 and report["clipped_values"] > 20000 and report["stereo_correlation"] < -0.8
    for left, right in ((tone, [0] * 40000 + tone[:8000]), ([0] * 40000 + tone[:8000], tone)):
        write_wav(path, left, right)
        report = analysis.wav_report(str(path))
        assert report["silence_at_start_seconds"] == report["silence_at_end_seconds"] == 0, "one channel sounds all the time"
    write_wav(path, [0] * 100, [0] * 100)
    assert analysis.wav_report(str(path))["silent"] is True
    path.write_bytes(b"RIFF")
    with pytest.raises(ValueError, match="WAV"):
        analysis.wav_report(str(path))


def test_tools(tracker):
    tracker.start_api()
    mcp = Mcp(tracker.environment())
    try:
        mcp("synthesize_sample", sample=1, kind="triangle")
        mcp("synthesize_sample", sample=2, kind="kick")
        scale = ["C-2", "E-2", "G-2", "C-3", "A-2", "F-2", "D-2", "B-2"]
        mcp("set_notes", cells=[{"pattern": 0, "row": 8 * i, "channel": 1, "note": n, "sample": 1} for i, n in enumerate(scale)]
            + [{"pattern": 0, "row": r, "channel": 2, "note": "C-2", "sample": 2} for r in range(0, 64, 16)])
        assert mcp("analyze_pattern", pattern=0)["channels"][1]["notes"] == 4
        song = mcp("analyze_song")
        assert song["seconds"] == 7.7 and song["tonality"]["key"] == "C major"
        channels = mcp("get_channel_activity")["channels"]
        assert channels[0]["sounding_percent"] == 100 and 5 < channels[1]["sounding_percent"] < 25
        assert mcp("analyze_sample", sample=1)["pitch"]["note_at_C-2"].startswith("C4")
        assert mcp("analyze_sample", sample=2)["pitch"] is None and mcp("analyze_sample", sample=3)["empty"] is True
        path = str(tracker.files / "a.wav")
        mcp("mute_channel", channel=2)
        result = mcp("render_wav", path=path)
        assert result["state"] == "done" and "[2]" in result["warning"]
        audio = mcp("analyze_rendered_audio", path=path)
        assert audio["seconds"] == pytest.approx(7.68, abs=0.05) and not audio["silent"]
        for bad in ("/etc/passwd", path + "x", "a.wav", str(tracker.files) + "/../secret.wav"):
            with pytest.raises(ToolFailed):
                mcp("analyze_rendered_audio", path=bad)
        with pytest.raises(ToolFailed, match="max_seconds"):
            mcp("render_wav", path=str(tracker.files / "b.wav"), loops=50, max_seconds=1)
        # a render that runs on can be followed and cancelled
        mcp("set_notes", cells=[{"pattern": 0, "row": 0, "channel": 3, "effect": "F1F"}])
        mcp("set_order_list", order=[0] * 128)
        running = mcp("render_wav", path=str(tracker.files / "c.wav"), loops=50, max_seconds=3600, wait_seconds=0)
        assert running["state"] == "running"
        assert mcp("cancel_render")["state"] == "cancelled" and mcp("get_render_status")["state"] == "cancelled"
    finally:
        mcp.close()
