"""M1: socket, framing, limits, lifecycle and reading. Everything runs against the real tracker."""
import json
import os
import random
import signal
import stat
import time
from itertools import pairwise

import pytest
from apiclient import Api, ApiError
from modfile import PERIODS, Module, Sample, square_wave_module


def test_off_by_default(tracker):
    proc = tracker.start(variant="release")
    time.sleep(1.5)
    assert proc.poll() is None
    assert not (tracker.runtime / "pt2-mcp").exists()


def test_plain_build_ignores_the_variable(tracker):
    proc = tracker.start(variant="plain", PT2_MCP="1")
    time.sleep(1.5)
    assert proc.poll() is None
    assert not (tracker.runtime / "pt2-mcp").exists()


def test_private_socket_removed_on_exit(tracker):
    api = tracker.start_api()
    path = tracker.socket_path
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert api("ping") == {"pong": True}
    version = api("get_version")
    assert version["api"] == 1 and version["tracker"] == "1.95" and version["pid"] == tracker.proc.pid
    assert "get_pattern" in api("get_capabilities")["methods"]
    tracker.quit()
    assert not path.exists()


def test_stale_socket_is_replaced_but_live_one_is_not(tracker):
    path = str(tracker.runtime / "own.sock")
    first = tracker.start(PT2_MCP="1", PT2_MCP_SOCKET=path)
    deadline = time.monotonic() + 10
    while not os.path.exists(path):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    second = tracker.start(PT2_MCP="1", PT2_MCP_SOCKET=path)
    time.sleep(1.5)
    assert second.poll() is None, "the tracker must keep working without the API"
    api = Api(path)
    assert api("get_version")["pid"] == first.pid
    api.close()
    first.send_signal(signal.SIGKILL)
    first.wait()
    third = tracker.start(PT2_MCP="1", PT2_MCP_SOCKET=path)
    deadline = time.monotonic() + 10
    while True:
        try:
            api = Api(path)
            break
        except OSError:
            assert time.monotonic() < deadline
            time.sleep(0.05)
    assert api("get_version")["pid"] == third.pid
    api.close()


def test_open_runtime_directory_is_refused(tracker):
    (tracker.runtime / "pt2-mcp").mkdir(mode=0o755)
    proc = tracker.start(PT2_MCP="1")
    time.sleep(1.5)
    assert proc.poll() is None
    assert list((tracker.runtime / "pt2-mcp").iterdir()) == []


@pytest.mark.parametrize(("line", "code"), [
    (b"not json", "PARSE"),
    (b"[1,2]", "PARSE"),
    (b"", "PARSE"),
    (b"[" * 100 + b"]" * 100, "PARSE"),
    (b'{"v":1,"id":1,"method":"ping"} trailing', "PARSE"),
    (b'{"v":1,"id":1,"method":"pi\\u0000ng"}', "PARSE"),
    (b'{"v":1,"id":1,"method":"ping\x00"}', "PARSE"),
    (b'{"id":1,"method":"ping"}', "VERSION"),
    (b'{"v":2,"id":1,"method":"ping"}', "VERSION"),
    (b'{"v":1,"method":"ping"}', "INVALID"),
    (b'{"v":1,"id":1.5,"method":"ping"}', "INVALID"),
    (b'{"v":1,"id":1e999,"method":"ping"}', "INVALID"),
    (b'{"v":1,"id":1,"method":7}', "INVALID"),
    (b'{"v":1,"id":1,"method":"nope"}', "UNKNOWN_METHOD"),
    (b'{"v":1,"id":1,"method":"ping","params":[]}', "INVALID"),
    (b'{"v":1,"id":1,"method":"ping","params":{"x":1}}', "INVALID"),
    (b'{"v":1,"id":1,"method":"ping","extra":1}', "INVALID"),
    (b'{"v":1,"id":1,"method":"get_pattern"}', "INVALID"),
    (b'{"v":1,"id":1,"method":"get_pattern","params":{"patterns":[100]}}', "INVALID"),
    (b'{"v":1,"id":1,"method":"get_pattern","params":{"patterns":["0"]}}', "INVALID"),
    (b'{"v":1,"id":1,"method":"get_pattern","params":{"patterns":[]}}', "INVALID"),
])
def test_bad_requests(shared, line, code):
    api = Api(shared.socket_path)
    assert api.raw(line)["error"]["code"] == code
    assert api("ping") == {"pong": True}, "the connection stays usable"
    api.close()


@pytest.fixture(scope="module")
def shared(tmp_path_factory):
    """One tracker for tests that do not change anything."""
    import conftest
    instance = conftest.Tracker(tmp_path_factory.mktemp("shared"))
    instance.start_api()
    yield instance
    instance.assert_healthy()
    instance.apis[0].close()
    instance.quit()


def test_oversized_line(shared):
    api = Api(shared.socket_path)
    try:
        api.send_raw(b"x" * (1024 * 1024 + 100))
    except OSError:
        pass  # refused while sending
    assert api.read()["error"]["code"] == "TOO_LARGE"
    api.close()


def test_half_a_line_times_out(shared):
    api = Api(shared.socket_path)
    api.send_raw(b'{"v":1,')
    started = time.monotonic()
    assert api.read() is None
    assert 4 < time.monotonic() - started < 7
    api.close()


def test_fifth_connection_is_refused(tracker):
    tracker.start_api()
    more = [tracker.connect() for _ in range(3)]
    for api in more:
        api("ping")
    extra = tracker.connect()
    assert extra.read()["error"]["code"] == "BUSY"
    more[0].close()
    time.sleep(0.1)
    assert tracker.connect()("ping") == {"pong": True}


def test_repeated_connections_and_pipelining(shared):
    for _ in range(100):
        api = Api(shared.socket_path)
        assert api("ping") == {"pong": True}
        api.close()
    api = Api(shared.socket_path)
    api.send_raw(b"".join(b'{"v":1,"id":%d,"method":"ping"}\n' % i for i in range(50)))
    assert [api.read()["id"] for _ in range(50)] == list(range(50))
    api.close()
    assert len(os.listdir(f"/proc/{shared.proc.pid}/fd")) < 60


def test_random_and_mutated_lines(tracker):
    """10 000 hostile lines under ASan. Each gets an answer."""
    rng = random.Random(1)
    good = [json.dumps({"v": 1, "id": 1, "method": m, "params": p}).encode() for m, p in [
        ("ping", {}), ("get_pattern", {"patterns": [0, 1]}), ("get_song_info", {}), ("list_samples", {}), ("get_capabilities", {})]]
    lines = []
    for _ in range(10000):
        data = bytearray(rng.choice(good))
        for _ in range(rng.randint(1, 4)):
            kind, at = rng.randint(0, 3), rng.randrange(len(data))
            if kind == 0:
                data[at] = rng.randrange(256)
            elif kind == 1:
                del data[at:at + rng.randint(1, 8)]
            elif kind == 2:
                data[at:at] = rng.choice([b"1e400", b"-1", b"[[[[", b"null", b'"', b"\\u", b"99999999999", b"{}"])
            else:
                data = bytearray(rng.randbytes(rng.randint(1, 60)))
            if not data:
                data = bytearray(b"x")
        lines.append(bytes(data).replace(b"\n", b" "))
    api = tracker.start_api(variant="asan")
    for start in range(0, len(lines), 50):
        batch = lines[start:start + 50]
        api.send_raw(b"\n".join(batch) + b"\n")
        for line in batch:
            assert api.read() is not None, line
    assert tracker.connect()("ping") == {"pong": True}
    tracker.assert_healthy()


def known_module() -> Module:
    rng = random.Random(2)
    patterns = {n: {(rng.randrange(64), rng.randrange(4)): (rng.choice([*PERIODS, 1, 999, 4095]), rng.randrange(32),
                                                            rng.randrange(16), rng.randrange(256)) for _ in range(80)}
                for n in (0, 1, 7, 99)}
    return Module(name="known song", order=[0, 7, 1, 99], patterns=patterns,
                  samples=[Sample("first", bytes(range(100)), finetune=15, volume=33, loop_start=10, loop_length=20),
                           Sample("second", b"\x00\x00\x05\x06", finetune=7)])


def test_reads_a_known_module_exactly(tracker):
    module = known_module()
    (tracker.cwd / "known.mod").write_bytes(module.to_bytes())
    api = tracker.start_api("known.mod")
    info = api("get_song_info")
    assert info["title"] == "known song"
    assert info["order"] == [0, 7, 1, 99]
    assert [p["pattern"] for p in info["patterns"]] == [0, 1, 7, 99]
    assert info["patterns_saved"] == 100 and info["patterns_not_saved"] == []
    assert info["file_bytes"] == len(module.to_bytes())
    assert info["modified"] is False
    for number in (0, 1, 7, 50, 99):
        cells = api("get_pattern", patterns=[number])["patterns"][0]["cells"]
        expected = module.patterns.get(number, {})
        assert cells == [list(expected.get((row, ch), (0, 0, 0, 0))) for row in range(64) for ch in range(4)]
    first, second = api("list_samples")["samples"][:2]
    assert (first["name"], first["length"], first["finetune"], first["volume"]) == ("first", 100, -1, 33)
    assert (first["loop_start"], first["loop_length"], first["looped"]) == (10, 20, True)
    assert (second["sample"], second["finetune"], second["looped"]) == (2, 7, False)
    assert api("get_song_info") == info, "reading must not change anything"


def test_consistent_position_and_audio_during_playback(tracker):
    module = Module(order=[3, 1, 2], patterns={n: {(0, 0): (428, 1, 0xF, 1)} for n in (1, 2, 3)},
                    samples=square_wave_module().samples)
    (tracker.cwd / "song.mod").write_bytes(module.to_bytes())
    api = tracker.start_api("song.mod", variant="release")
    states = []
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        state = api("get_playback_state")
        assert state["playing"] and state["mode"] == "play"
        assert state["pattern"] == [3, 1, 2][state["position"]]
        states.append((state["position"], state["row"]))
    assert len(states) > 200
    assert len({p for p, _ in states}) == 3
    moves = [b != a for a, b in pairwise(states)]
    assert sum(moves) > 100


def test_round_trip_time(shared):
    api = Api(shared.socket_path)
    started = time.monotonic()
    for _ in range(60):
        api("ping")
    average = (time.monotonic() - started) / 60
    api.close()
    print(f"average round trip {average * 1000:.1f} ms")
    assert average < 0.05


def test_answers_while_a_dialog_is_open(tracker):
    """The human enters a note, then closes the window: 'REALLY QUIT ?' blocks the main loop."""
    api = tracker.start_gui()
    tracker.keys.press("space", "q")
    assert api("get_playback_state")["mode"] == "edit"
    assert api("get_song_info")["modified"] is True
    assert api("get_pattern", patterns=[0])["patterns"][0]["cells"][0][0] in PERIODS
    tracker.proc.send_signal(signal.SIGINT)
    time.sleep(0.5)
    state = api("get_playback_state")
    assert state["busy"] == "dialog"
    tracker.keys.press("n")
    time.sleep(0.2)
    assert api("get_playback_state")["busy"] is None
    tracker.assert_healthy()


def test_unknown_methods_raise(shared):
    api = Api(shared.socket_path)
    with pytest.raises(ApiError) as error:
        api("quit")
    assert error.value.code == "UNKNOWN_METHOD"
    api.close()
