"""M4: samples through the raw API."""
import base64
import itertools
import random
import struct
import time

import pytest
from apiclient import ApiError
from conftest import Tracker
from modfile import parse
from soundfile import aiff, chunk, iff, signed8, sine, wav


@pytest.fixture(scope="module")
def shared(tmp_path_factory):
    instance = Tracker(tmp_path_factory.mktemp("sample"))
    instance.start_api()
    yield instance
    instance.assert_healthy()
    instance.apis[0].close()
    instance.proc.kill()
    instance.proc.wait()


@pytest.fixture
def api(shared):
    shared.apis[0]("new_song", discard_unsaved=True)
    return shared.apis[0]


def data_of(api, sample: int) -> bytes:
    return base64.b64decode(api("get_sample_data", sample=sample)["data"])


def fails(api, code: str, method: str, **params) -> ApiError:
    with pytest.raises(ApiError) as error:
        api(method, **params)
    assert error.value.code == code, error.value
    return error.value


TONE = sine(1000, 40)


def test_import_formats(api, shared):
    s8 = signed8(TONE)
    u8 = bytes(b ^ 0x80 for b in s8)
    s16 = struct.pack("<1000h", *(round(v * 16000) for v in TONE))
    f32 = struct.pack("<1000f", *(v * 0.25 for v in TONE))
    stereo = struct.pack("<2000h", *(round(v * 16000) for v in TONE for _ in range(2)))
    s24 = b"".join(round(v * 4000000).to_bytes(3, "little", signed=True) for v in TONE)
    files = {
        "u8.wav": (wav(u8), {}), "s16.wav": (wav(s16, bits=16), {}), "f32.wav": (wav(f32, bits=32, fmt=3), {}), "s24.wav": (wav(s24, bits=24), {}),
        "stereo.wav": (wav(stereo, bits=16, channels=2), {}), "a.aiff": (aiff(s8), {}),
        "a16.aiff": (aiff(struct.pack(">1000h", *(round(v * 16000) for v in TONE)), bits=16), {}),
        "a.iff": (iff(s8), {}), "a.raw": (s8, {"format": "raw"}),
    }
    for number, (name, (data, extra)) in enumerate(files.items(), start=1):
        (shared.files / name).write_bytes(data)
        reply = api("import_sample", sample=number, path=str(shared.files / name), **extra)
        info = reply["samples"][0]
        assert (info["length"], info["volume"], info["looped"], info["name"]) == (1000, 64, False, name.rsplit(".", 1)[0]), name
        assert reply["source_rate"] == (None if extra else 16574)
        got = struct.unpack("1000b", data_of(api, number))
        assert max(abs(a - round(b * 127)) for a, b in zip(got[2:], TONE[2:])) <= 1, name
    assert api("get_playback_state")["current_sample"] == 1, "the human's selected sample must stay"
    assert api("get_playback_state")["busy"] is None


def test_loop_and_volume_survive_export_and_import(api, shared):
    data = signed8(TONE)
    path = str(shared.files / "export.wav")
    api("set_sample_data", sample=4, data=base64.b64encode(data).decode(), name="loopy", volume=40, loop_start=200, loop_length=400)
    api("export_sample", sample=4, path=path)
    fails(api, "EXISTS", "export_sample", sample=4, path=path)
    fails(api, "NOT_FOUND", "export_sample", sample=5, path=str(shared.files / "none.wav"))
    fails(api, "INVALID", "export_sample", sample=4, path=str(shared.files / "none.txt"))
    info = api("import_sample", sample=9, path=path)["samples"][0]
    assert (info["volume"], info["loop_start"], info["loop_length"]) == (40, 200, 400)
    assert data_of(api, 9) == data


def test_downsampling_never_asks(api, shared):
    path = str(shared.files / "hi.wav")
    values = sine(40000, 100)
    (shared.files / "hi.wav").write_bytes(wav(struct.pack("<40000h", *(round(v * 30000) for v in values)), rate=44100, bits=16))
    down = api("import_sample", sample=1, path=path)
    assert (down["samples"][0]["length"], down["source_rate"], down["sample_rate"]) == (20000, 44100, 22050)
    full = api("import_sample", sample=2, path=path, downsample=False)
    assert (full["samples"][0]["length"], full["sample_rate"]) == (40000, 44100)
    for sample, cycle in ((1, 50), (2, 100)):
        got = struct.unpack(f"{len(data_of(api, sample))}b", data_of(api, sample))
        rising = sum(a < 0 <= b for a, b in itertools.pairwise(got))
        assert abs(rising - len(got) / cycle) <= 2


def test_too_long_samples(api, shared):
    path = str(shared.files / "long.raw")
    (shared.files / "long.raw").write_bytes(bytes(70000))
    fails(api, "TOO_LARGE", "import_sample", sample=1, path=path, format="raw")
    reply = api("import_sample", sample=1, path=path, format="raw", truncate=True)
    assert reply["truncated"] and reply["samples"][0]["length"] == 65534
    assert api("list_samples")["samples"][1]["length"] == 0, "the next slot must not be touched"


def test_refused_files_change_nothing(api, shared):
    good = wav(bytes(range(256)))
    files = {
        "flac": b"fLaC" + bytes(100), "text": b"hello, this is not a sound file", "cut": good[:-1], "short": good[:30], "empty": b"",
        "nodata": wav(b""), "bits": wav(bytes(256), bits=12), "channels": wav(bytes(256), channels=6), "adpcm": wav(bytes(256), fmt=2),
        "nan": wav(struct.pack("<4f", 1, float("nan"), 0, 1), bits=32, fmt=3), "inf": wav(struct.pack("<4f", 1, float("inf"), 0, 1), bits=32, fmt=3),
        "loop": wav(bytes(256), loop=(0x80000000, 0x80000010)), "aiff24": aiff(bytes(300), bits=24),
        "hugechunk": b"RIFF\xff\xff\xff\xffWAVE" + b"junk\xff\xff\xff\xff" + bytes(100),
    }
    api("set_sample_data", sample=1, data="AAECAwQF", name="old")
    before = api("list_samples"), api("get_song_info")
    for name, data in files.items():
        (shared.files / name).write_bytes(data)
        fails(api, "FORMAT", "import_sample", sample=1, path=str(shared.files / name))
    (shared.files / "ok.wav").write_bytes(good)
    ok = str(shared.files / "ok.wav")
    fails(api, "INVALID", "import_sample", sample=1, path=ok, downsample=True)
    fails(api, "INVALID", "import_sample", sample=1, path=ok, format="wav")
    fails(api, "FORMAT", "import_sample", sample=1, path=ok, format="raw")
    fails(api, "INVALID", "import_sample", sample=32, path=ok)
    fails(api, "CONFLICT", "import_sample", sample=1, path=ok, expect={"samples": {"1": "0" * 16}})
    assert (api("list_samples"), api("get_song_info")) == before


@pytest.mark.parametrize("params", [
    {}, {"data": 5}, {"data": ""}, {"data": "AAE"}, {"data": "AAEC"}, {"data": "!!!!"}, {"data": "AA==AAEC"}, {"data": "A" * 100000},
    {"data": "AAECAwQF", "loop_start": 4, "loop_length": 4}, {"data": "AAECAwQF", "volume": 65}, {"data": "AAECAwQF", "sample": 0},
])
def test_bad_raw_data(api, params):
    fails(api, "INVALID", "set_sample_data", **{"sample": 1, **params})


def test_raw_data_round_trip_and_undo(api):
    data = bytes(range(256)) * 4
    api("set_sample_data", sample=31, data=base64.b64encode(data).decode(), loop_start=0, loop_length=1024)
    assert data_of(api, 31) == data
    part = api("get_sample_data", sample=31, offset=100, length=5)
    assert base64.b64decode(part["data"]) == data[100:105]
    api("set_sample_data", sample=31, data="AAECAw==")
    assert data_of(api, 31) == b"\0\0\x02\x03", "without a loop the first two bytes are silenced, as the tracker does"
    api("undo")
    assert data_of(api, 31) == data
    fails(api, "INVALID", "get_sample_data", sample=31, offset=1025)


@pytest.mark.parametrize("seed", range(4))
def test_mutated_files(tracker, seed):
    """Damaged sample files under ASan: imported or refused, never a crash, a dialog or a broken loop."""
    api = tracker.start_api()
    rng = random.Random(seed)
    values = struct.pack("<400h", *(rng.randrange(-32768, 32768) for _ in range(400)))
    good = [wav(values, bits=16, channels=2, loop=(10, 100)), wav(values, rate=44100, loop=(10, 700)), wav(values, bits=24), wav(values, bits=32, fmt=3),
            aiff(values, bits=16), aiff(values, rate=44100), iff(values, loop=(10, 100)), iff(values, rate=30000),
            wav(values)[:12] + chunk(b"LIST", b"INFO" + chunk(b"INAM", b"some name")) + wav(values)[12:]]
    path = tracker.files / "m"
    imported = 0
    for _ in range(400):
        data = bytearray(rng.choice(good))
        for _ in range(rng.randint(1, 4)):
            at = rng.randrange(min(len(data), 100)) if rng.random() < 0.8 else rng.randrange(len(data))
            data[at] = rng.choice([0, 1, 0x7F, 0x80, 0xFF, rng.randrange(256)])
        path.write_bytes(data[:rng.randrange(1, len(data))] if rng.random() < 0.1 else data)
        try:
            info = api("import_sample", sample=rng.randint(1, 31), path=str(path), truncate=True)["samples"][0]
            imported += 1
            assert info["length"] % 2 == 0 and 0 <= info["volume"] <= 64
            assert not info["looped"] or info["loop_start"] + info["loop_length"] <= info["length"]
            assert info["loop_start"] >= 0 and info["loop_length"] >= 2
        except ApiError as error:
            assert error.code == "FORMAT", error
    assert imported > 50
    assert api("get_playback_state")["busy"] is None
    out = tracker.files / "x.mod"
    api("save_module", path=str(out))
    parse(out.read_bytes())
    tracker.assert_healthy()


def test_replacing_a_sounding_sample(tracker):
    """A human holds a note while the agent replaces the sample."""
    api = tracker.start_gui()
    api("set_sample_data", sample=1, data=base64.b64encode(bytes(60000)).decode(), loop_start=0, loop_length=60000)
    tracker.keys.press("q")
    for i in range(20):
        api("set_sample_data", sample=1, data=base64.b64encode(bytes([i] * 2 * (i + 1))).decode())
        api("undo")
        tracker.keys.press("w", hold=0.02)
    time.sleep(0.2)
    tracker.assert_healthy()
