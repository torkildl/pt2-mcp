"""M3 and M6: editing, files, history and safety through the raw API, against the real tracker."""
import base64
import os
import random
import subprocess
import threading
import time

import pytest
from apiclient import ApiError
from conftest import ROOT
from modfile import PERIODS, Module, Sample, parse, square_wave_module

C2 = PERIODS[12]


def cells_of(api, pattern: int) -> list[list[int]]:
    return api("get_pattern", patterns=[pattern])["patterns"][0]["cells"]


def everything(api) -> tuple:
    return api("get_song_info"), api("list_samples"), api("get_pattern", patterns=list(range(16)))


def fails(api, code: str, method: str, **params) -> ApiError:
    with pytest.raises(ApiError) as error:
        api(method, **params)
    assert error.value.code == code, error.value
    return error.value


@pytest.fixture
def api(tracker):
    return tracker.start_api()


def test_batch_edit_and_null_fields(api):
    reply = api("apply_edits", ops=[
        {"op": "cells", "pattern": 3, "cells": [[0, 1, C2, 5, 12, 64], [63, 4, 113, 31, 15, 255]]},
        {"op": "copy_pattern", "from": 3, "to": 7},
        {"op": "cells", "pattern": 7, "cells": [[0, 1, None, None, 0, 0]]},
        {"op": "order", "order": [3, 7, 3]},
        {"op": "title", "title": "batch"},
        {"op": "sample", "sample": 31, "name": "last", "volume": 12, "finetune": -8}])
    assert reply["changed"] and [p["pattern"] for p in reply["patterns"]] == [3, 7]
    assert cells_of(api, 3)[0] == [C2, 5, 12, 64] and cells_of(api, 3)[255] == [113, 31, 15, 255]
    assert cells_of(api, 7)[0] == [C2, 5, 0, 0], "null keeps, 0 clears"
    info = api("get_song_info")
    assert (info["title"], info["order"], info["modified"]) == ("batch", [3, 7, 3], True)
    last = api("list_samples")["samples"][30]
    assert (last["name"], last["volume"], last["finetune"]) == ("last", 12, -8)
    assert api("apply_edits", ops=[{"op": "clear_pattern", "pattern": 9}]) == {"changed": False}


GOOD = {"op": "cells", "pattern": 0, "cells": [[0, 1, C2, 1, 0, 0]]}


@pytest.mark.parametrize("bad", [
    {"op": "cells", "pattern": 100, "cells": []},
    {"op": "cells", "pattern": -1, "cells": []},
    {"op": "cells", "pattern": 0},
    {"op": "cells", "pattern": 0, "cells": [[64, 1, 0, 0, 0, 0]]},
    {"op": "cells", "pattern": 0, "cells": [[0, 0, 0, 0, 0, 0]]},
    {"op": "cells", "pattern": 0, "cells": [[0, 5, 0, 0, 0, 0]]},
    {"op": "cells", "pattern": 0, "cells": [[None, 1, 0, 0, 0, 0]]},
    {"op": "cells", "pattern": 0, "cells": [[0, 1, 427, 0, 0, 0]]},
    {"op": "cells", "pattern": 0, "cells": [[0, 1, 0, 32, 0, 0]]},
    {"op": "cells", "pattern": 0, "cells": [[0, 1, 0, 0, 16, 0]]},
    {"op": "cells", "pattern": 0, "cells": [[0, 1, 0, 0, 0, 256]]},
    {"op": "cells", "pattern": 0, "cells": [[0, 1, 0, 0, 0.5, 0]]},
    {"op": "cells", "pattern": 0, "cells": [[0, 1, 0, 0, 0]]},
    {"op": "cells", "pattern": 0, "cells": [[0, 1, 0, 0, 0, 0, 0]]},
    {"op": "cells", "pattern": 0, "cells": [7]},
    {"op": "cells", "pattern": 0, "cells": [], "extra": 1},
    {"op": "copy_pattern", "from": 0, "to": 100},
    {"op": "order", "order": []},
    {"op": "order", "order": [0] * 129},
    {"op": "order", "order": [0, 100]},
    {"op": "title", "title": "x" * 21},
    {"op": "title", "title": "blåbær"},
    {"op": "sample", "sample": 0},
    {"op": "sample", "sample": 32},
    {"op": "sample", "sample": 1, "volume": 65},
    {"op": "sample", "sample": 1, "finetune": 8},
    {"op": "sample", "sample": 1, "name": "x" * 23},
    {"op": "sample", "sample": 1, "loop_start": 1, "loop_length": 4},
    {"op": "sample", "sample": 1, "loop_start": 120, "loop_length": 10},
    {"op": "sample", "sample": 2, "loop_length": 4},
    {"op": "unknown"},
    {},
    7,
])
def test_invalid_operation_leaves_song_unchanged(module_tracker, bad):
    api = module_tracker
    before = everything(api)
    error = fails(api, "INVALID", "apply_edits", ops=[GOOD, {"op": "title", "title": "no"}, bad])
    assert error.data["path"].startswith("ops[2]")
    assert everything(api) == before


@pytest.fixture(scope="module")
def module_tracker(tmp_path_factory):
    import conftest
    instance = conftest.Tracker(tmp_path_factory.mktemp("edit"))
    module = square_wave_module()
    (instance.files / "a.mod").write_bytes(module.to_bytes())
    api = instance.start_api()
    api("load_module", path=str(instance.files / "a.mod"))
    yield api
    instance.assert_healthy()
    instance.close()


def test_dry_run(api):
    before = everything(api)
    assert api("apply_edits", ops=[GOOD], dry_run=True) == {"changed": False}
    assert everything(api) == before


def test_busy_while_playing(api, tracker):
    api("play", mode="song")
    for method, params in [("apply_edits", {"ops": [GOOD]}), ("new_song", {}), ("undo", {}), ("save_module", {"path": str(tracker.files / "x.mod")})]:
        assert fails(api, "BUSY", method, **params).data == {"reason": "playing"}
    assert fails(api, "BUSY", "apply_edits", ops=[GOOD]).data["reason"] == "playing"
    api("stop")
    assert api("apply_edits", ops=[GOOD])["changed"]


def test_random_edits_save_and_reload(api, tracker):
    """The complete pattern space, saved by the tracker, read by an independent parser, loaded again."""
    rng = random.Random(3)
    patterns = {n: {(rng.randrange(64), rng.randrange(4)): (rng.choice([0, *PERIODS]), rng.randrange(32), rng.randrange(16), rng.randrange(1, 256))
                    for _ in range(200)} for n in range(100)}
    order = [*range(100), 5, 5]
    for start in range(0, 100, 10):
        api("apply_edits", ops=[{"op": "cells", "pattern": n, "cells": [[r, c + 1, *v] for (r, c), v in patterns[n].items()]}
                                for n in range(start, start + 10)])
    api("apply_edits", ops=[{"op": "order", "order": order}, {"op": "title", "title": "random"}])
    path = tracker.files / "random.mod"
    reply = api("save_module", path=str(path))
    assert reply["bytes"] == path.stat().st_size and reply["patterns_not_saved"] == []
    assert api("get_song_info")["modified"] is False
    saved = parse(path.read_bytes())
    assert saved.name == "random" and saved.order == order and saved.patterns == patterns
    before = everything(api)
    api("new_song")
    assert api("get_song_info")["patterns"] == []
    api("load_module", path=str(path))
    after = everything(api)
    assert after[0]["song_etag"] == before[0]["song_etag"] and after[2] == before[2]
    assert list(tracker.files.iterdir()) == [path], "no temporary files left"


def test_unsaved_work_is_protected(api, tracker):
    path = tracker.files / "a.mod"
    path.write_bytes(square_wave_module().to_bytes())
    api("apply_edits", ops=[GOOD])
    fails(api, "UNSAVED", "new_song")
    fails(api, "UNSAVED", "load_module", path=str(path))
    assert cells_of(api, 0)[0][0] == C2
    api("new_song", discard_unsaved=True)
    assert api("get_song_info")["patterns"] == []
    assert api("undo")["undone"] == "new_song"
    assert cells_of(api, 0)[0][0] == C2 and api("get_song_info")["modified"]
    api("load_module", path=str(path), discard_unsaved=True)
    assert api("list_samples")["samples"][0]["name"] == "square"
    api("undo")
    assert api("list_samples")["samples"][0]["length"] == 0 and cells_of(api, 0)[0][0] == C2


def test_patterns_that_would_be_lost(api, tracker):
    path = str(tracker.files / "loss.mod")
    reply = api("apply_edits", ops=[{**GOOD, "pattern": 4}])
    assert reply["patterns_not_saved"] == [4]
    assert fails(api, "PATTERN_LOSS", "save_module", path=path).data["patterns"] == [4]
    assert os.listdir(tracker.files) == []
    assert api("save_module", path=path, allow_pattern_loss=True)["patterns_not_saved"] == [4]


def test_existing_files_are_protected(api, tracker):
    path = tracker.files / "keep.mod"
    path.write_bytes(b"precious")
    fails(api, "EXISTS", "save_module", path=str(path))
    assert path.read_bytes() == b"precious"
    api("save_module", path=str(path), overwrite=True)
    parse(path.read_bytes())
    tracker.files.chmod(0o500)
    try:
        api("apply_edits", ops=[GOOD])
        old = path.read_bytes()
        fails(api, "IO", "save_module", path=str(path), overwrite=True)
        assert path.read_bytes() == old
        assert api("get_song_info")["modified"] is True, "a failed save must not look like a saved song"
    finally:
        tracker.files.chmod(0o700)


def test_path_restrictions(api, tracker):
    outside = tracker.cwd / "outside"
    outside.mkdir()
    (outside / "o.mod").write_bytes(square_wave_module().to_bytes())
    (tracker.cwd / "files-evil").mkdir()
    (tracker.files / "link.mod").symlink_to(outside / "o.mod")
    (tracker.files / "dir").symlink_to(outside)
    (tracker.files / "nowhere.mod").symlink_to(outside / "new.mod")
    (tracker.files / "folder.mod").mkdir()
    os.mkfifo(tracker.files / "pipe.mod")
    inside = str(tracker.files)
    for path in (f"{outside}/o.mod", f"{inside}/../outside/o.mod", f"{inside}/link.mod", f"{inside}/dir/o.mod", "/etc/passwd",
                 f"{inside}-evil/x.mod", inside):
        fails(api, "FORBIDDEN", "load_module", path=path)
        fails(api, "FORBIDDEN", "save_module", path=path, overwrite=True)
        fails(api, "FORBIDDEN", "import_sample", sample=1, path=path)
        fails(api, "FORBIDDEN", "check_module", path=path)
    fails(api, "FORBIDDEN", "save_module", path=f"{inside}/nowhere.mod", overwrite=True)
    fails(api, "FORBIDDEN", "save_module", path=f"{inside}/dir/new.mod")
    for path in ("relative.mod", "", "~/x.mod", f"{inside}/folder.mod", f"{inside}/pipe.mod", f"{inside}/x.txt", f"{inside}/.mod", f"{inside}/..",
                 "/" + "x" * 5000):
        with pytest.raises(ApiError) as error:
            api("save_module", path=path)
        assert error.value.code in ("INVALID", "EXISTS", "FORBIDDEN"), path
    fails(api, "INVALID", "load_module", path=f"{inside}/pipe.mod")
    fails(api, "NOT_FOUND", "load_module", path=f"{inside}/missing.mod")
    fails(api, "NOT_FOUND", "save_module", path=f"{inside}/missing/x.mod")
    assert sorted(os.listdir(outside)) == ["o.mod"]
    assert api("save_module", path=f"{inside}/æøå sang.mod")["path"].endswith("æøå sang.mod")


def test_no_directories_means_no_files(tracker):
    api = tracker.start_api(PT2_MCP_ROOTS="")
    fails(api, "FORBIDDEN", "save_module", path=str(tracker.files / "x.mod"))
    fails(api, "FORBIDDEN", "load_module", path="/etc/passwd")
    assert api("get_capabilities")["roots"] == []


def test_damaged_modules(api, tracker):
    rng = random.Random(4)
    module = Module(order=[0, 2, 1], patterns={n: {(5, 1): (C2, 1, 0, 0)} for n in range(3)},
                    samples=[Sample("a", bytes(300), loop_start=10, loop_length=100), Sample("b", bytes(50))])
    good = module.to_bytes()
    path = tracker.files / "m.mod"
    files = [good[:n] for n in (0, 3, 100, 1083, 1084, 2107, 2108, 3000, len(good) - 1)]
    files += [b"PP20" + good[4:], b"XPKF" + good[4:], good[:1080] + b"8CHN" + good[1084:], good[:950] + b"\0" + good[951:], good[:950] + b"\xff" + good[951:],
              good[:960] + b"\x64" + good[961:]]
    before = everything(api)
    for data in files:
        path.write_bytes(data)
        assert api("check_module", path=str(path))["valid"] is False
        fails(api, "FORMAT", "load_module", path=str(path))
    assert everything(api) == before
    loaded = 0
    for _ in range(300):
        data = bytearray(good)
        for _ in range(rng.randint(1, 6)):
            data[rng.randrange(1084) if rng.random() < 0.8 else rng.randrange(len(data))] = rng.randrange(256)
        path.write_bytes(data)
        valid = api("check_module", path=str(path))["valid"]
        try:
            api("load_module", path=str(path), discard_unsaved=True)
            assert valid
            loaded += 1
            api("play", mode="song")
            api("stop")
        except ApiError as error:
            assert error.code == "FORMAT" and not valid
    assert loaded > 20
    tracker.assert_healthy()


def test_conflicts(api):
    empty = api("get_capabilities")["empty_etags"]
    api("apply_edits", ops=[GOOD], expect={"patterns": {"0": empty["pattern"]}, "samples": {"1": empty["sample"]}, "structure": empty["structure"]})
    before = everything(api)
    for expect, changed in [({"patterns": {"0": empty["pattern"]}}, ["pattern 0"]), ({"structure": "0" * 16}, ["structure"]),
                            ({"song": "0" * 16}, ["song"]), ({"samples": {"31": "x"}}, ["sample 31"])]:
        assert fails(api, "CONFLICT", "apply_edits", ops=[{"op": "title", "title": "x"}], expect=expect).data["changed"] == changed
    for expect in (7, {"patterns": []}, {"patterns": {"100": "x"}}, {"patterns": {"": "x"}}, {"patterns": {"0": 1}}, {"song": 1}, {"other": "x"}):
        fails(api, "INVALID", "apply_edits", ops=[GOOD], expect=expect)
    assert everything(api) == before


def test_undo_and_checkpoints(api, tracker):
    fails(api, "NOT_FOUND", "undo")
    states = [everything(api)[1:]]
    for i in range(5):
        api("apply_edits", ops=[{"op": "cells", "pattern": i, "cells": [[i, 1, C2, i, 0, 0]]}, {"op": "title", "title": f"t{i}"}], label=f"step {i}")
        states.append(everything(api)[1:])
    mark = api("create_checkpoint", label="five")
    assert api("get_history")["undo"] == [f"step {i}" for i in range(4, -1, -1)]
    for i in range(4, -1, -1):
        assert api("undo")["undone"] == f"step {i}"
        assert everything(api)[1:] == states[i]
    api("restore_checkpoint", id=mark["id"])
    assert everything(api)[1:] == states[5]
    api("undo")
    assert everything(api)[1:] == states[0]
    fails(api, "NOT_FOUND", "restore_checkpoint", id=99)
    for i in range(19):
        api("create_checkpoint", label=str(i))
    fails(api, "TOO_LARGE", "create_checkpoint", label="one too many")
    api("delete_checkpoint", id=mark["id"])
    api("create_checkpoint", label="fits")
    for i in range(130):
        api("apply_edits", ops=[{"op": "title", "title": str(i)}])
    assert len(api("get_history")["undo"]) == 100


# --- with a human at the keyboard ---


def test_human_edits_are_detected(tracker):
    api = tracker.start_gui()
    api("apply_edits", ops=[GOOD])
    seen = api("get_pattern", patterns=[0])["patterns"][0]["etag"]
    tracker.keys.press("space", "Down", "e")  # edit mode, one row down, a note
    note = [c for c in cells_of(api, 0) if any(c)]
    assert len(note) == 2, "the key press must have entered a note"
    error = fails(api, "CONFLICT", "apply_edits", ops=[{"op": "clear_pattern", "pattern": 0}], expect={"patterns": {"0": seen}})
    assert error.data["changed"] == ["pattern 0"]
    fails(api, "CONFLICT", "undo")
    assert [c for c in cells_of(api, 0) if any(c)] == note
    tracker.assert_healthy()


def test_agent_edit_is_drawn_and_human_undo_reverses_it(tracker):
    api = tracker.start_gui()
    time.sleep(0.3)
    before = tracker.screenshot()
    api("apply_edits", ops=[{"op": "cells", "pattern": 0, "cells": [[r, c, C2, 1, 12, 64] for r in range(8) for c in range(1, 5)]}])
    time.sleep(0.3)
    after = tracker.screenshot()
    assert sum(a != b for a, b in zip(before, after)) > 500, "the visible pattern must be redrawn"
    assert api("get_song_info")["modified"]
    tracker.keys.press("Control_L+u")
    assert not any(any(c) for c in cells_of(api, 0))
    tracker.assert_healthy()


def test_text_field_blocks_changes(tracker):
    api = tracker.start_gui()
    tracker.keys.click_in_tracker(150, 104)  # song name field
    assert api("get_playback_state")["busy"] == "text_edit"
    assert fails(api, "BUSY", "apply_edits", ops=[GOOD]).data["reason"] == "text_edit"
    tracker.keys.press("a", "Return")
    assert api("get_playback_state")["busy"] is None
    assert api("get_song_info")["title"] == "a"


def test_no_leaks_after_use(tracker):
    """The ASan build exits with an error if anything is leaked."""
    api = tracker.start_api()
    for i in range(3):
        api("apply_edits", ops=[GOOD, {"op": "title", "title": str(i)}])
        api("create_checkpoint", label="x")
        api("save_module", path=str(tracker.files / f"{i}.mod"))
        fails(api, "INVALID", "apply_edits", ops=[GOOD, {}])
        fails(api, "CONFLICT", "undo", expect={"song": "x"})
        api("load_module", path=str(tracker.files / f"{i}.mod"))
    tracker.quit()


def test_start_script(tracker):
    script = str(ROOT / "scripts/run-tracker.sh")
    tracker.proc = tracker.spawn([script, str(tracker.files)], env=tracker.environment())
    assert tracker.connect()("get_capabilities")["roots"] == [str(tracker.files.resolve())]
    assert tracker.spawn([script], env=tracker.environment(), stderr=subprocess.DEVNULL).wait(timeout=10) == 2


def test_long_samples_are_not_cut_silently(tracker):
    api = tracker.start_api()
    path = tracker.files / "long.mod"
    path.write_bytes(Module(patterns={0: {(0, 0): (428, 1, 0, 0)}}, samples=[Sample("long", b"\x20\xe0" * 60000)]).to_bytes())
    report = api("check_module", path=str(path))
    assert report["valid"] is False and "cut off" in report["problems"][0]
    fails(api, "TOO_LARGE", "load_module", path=str(path))
    assert api("get_song_info")["samples_used"] == 0
    api("load_module", path=str(path), truncate=True)
    assert api("list_samples")["samples"][0]["length"] == 65534


def test_file_that_changes_while_it_is_loaded(tracker):
    """The checked bytes must be the loaded bytes. Upstream's loader reads past the end of a truncated file (U2)."""
    api = tracker.start_api()
    good = Module(order=[0, 1, 2, 3], samples=square_wave_module().samples).to_bytes()
    path, done = tracker.files / "flip.mod", threading.Event()
    path.write_bytes(good)

    def flip():
        while not done.is_set():
            for data in (good[:3000], good):
                (tracker.files / "new").write_bytes(data)
                os.rename(tracker.files / "new", path)

    thread = threading.Thread(target=flip)
    thread.start()
    outcomes = set()
    try:
        end = time.monotonic() + 3
        while time.monotonic() < end:
            try:
                api("load_module", path=str(path), discard_unsaved=True)
                outcomes.add("loaded")
            except ApiError as error:
                outcomes.add(error.code)
    finally:
        done.set()
        thread.join()
    assert outcomes == {"loaded", "FORMAT"}, "the test must have hit both states"
    tracker.assert_healthy()


def test_overwriting_respects_permissions(tracker):
    api = tracker.start_api()
    path = tracker.files / "a.mod"
    path.write_bytes(b"precious")
    path.chmod(0o444)
    assert "write-protected" in fails(api, "IO", "save_module", path=str(path), overwrite=True).message
    assert path.read_bytes() == b"precious" and os.listdir(tracker.files) == ["a.mod"]
    path.chmod(0o600)
    api("save_module", path=str(path), overwrite=True)
    assert path.stat().st_mode & 0o777 == 0o600 and path.stat().st_size > 1084


def test_song_with_lost_patterns_is_still_unsaved(tracker):
    api = tracker.start_api()
    api("apply_edits", ops=[{"op": "cells", "pattern": 9, "cells": [[0, 1, 428, 1, 0, 0]]}])
    api("save_module", path=str(tracker.files / "a.mod"), allow_pattern_loss=True)
    fails(api, "UNSAVED", "new_song")


def test_odd_requests(tracker):
    api = tracker.start_api()
    etag = api("get_capabilities")["empty_etags"]["sample"]
    many = {f"{'0' * (i % 200)}{1 + i // 200}": etag for i in range(5000)}
    fails(api, "INVALID", "apply_edits", ops=[{"op": "title", "title": "x"}], expect={"samples": many})
    api("apply_edits", ops=[{"op": "title", "title": "a\\u0000"}])  # a backslash and five characters, not a NUL
    assert api("get_song_info")["title"] == "a\\u0000"
    assert api.raw(rb'{"v":1,"id":9,"method":"apply_edits","params":{"ops":[{"op":"title","title":"a\u0000b"}]}}')["error"]["code"] == "PARSE"


def test_undo_and_the_humans_restore_sample(tracker):
    """After an undo, the tracker's own RESTORE SAMPLE must not bring back what was undone."""
    api = tracker.start_gui()
    first, second = (base64.b64encode(data).decode() for data in (b"\x10\x20" * 50, b"\x30\x40" * 20))
    api("set_sample_data", sample=1, data=first)
    api("set_sample_data", sample=1, data=second)
    api("undo")
    etag = api("list_samples")["samples"][0]["etag"]
    tracker.keys.click_in_tracker(270, 38)
    time.sleep(0.2)
    tracker.keys.press("Control_L+z")
    time.sleep(0.2)
    assert api("get_playback_state")["busy"] == "dialog", "the tracker must have asked RESTORE SAMPLE"
    tracker.keys.press("y")
    time.sleep(0.3)
    sample = api("list_samples")["samples"][0]
    assert (sample["length"], sample["etag"]) == (100, etag)


def test_undo_leaves_other_samples_alone(tracker):
    """A human who shortened a sample can lengthen it again, also after an API undo of something else."""
    api = tracker.start_gui()
    api("set_sample_data", sample=1, data=base64.b64encode(b"\x10\x20" * 50).decode())
    original = api("list_samples")["samples"][0]
    for _ in range(3):
        tracker.keys.click_in_tracker(114, 71)
    assert api("list_samples")["samples"][0]["length"] == 94
    api("apply_edits", ops=[{"op": "title", "title": "t"}])
    api("undo")
    for _ in range(3):
        tracker.keys.click_in_tracker(103, 71)
    assert api("list_samples")["samples"][0] == original


def test_order_list_has_128_slots(api, tracker):
    """The slots behind the end decide how many patterns are saved, and nothing old may stay in them."""
    module = Module(order=[0, 5], patterns={5: {(0, 0): (428, 1, 0, 0)}}, samples=square_wave_module().samples)
    data = bytearray(module.to_bytes())
    data[950] = 1  # the song ends before pattern 5, which is still in the table and in the file
    path = tracker.files / "tail.mod"
    path.write_bytes(data)
    api("load_module", path=str(path))
    info = api("get_song_info")
    assert info["order"] == [0] and info["patterns_saved"] == 6 and info["patterns_not_saved"] == []
    api("save_module", path=str(tracker.files / "again.mod"))
    assert (tracker.files / "again.mod").read_bytes()[952:1080] == bytes(data[952:1080])
    reply = api("apply_edits", ops=[{"op": "order", "order": [0]}])
    assert reply["patterns_not_saved"] == [5]


def test_etag_covers_every_sample_setting(api):
    api("set_sample_data", sample=1, data=base64.b64encode(bytes(range(100))).decode())
    seen = set()
    for change in ({"name": "a"}, {"volume": 3}, {"finetune": 2}, {"loop_length": 40}, {"loop_length": 60}, {"loop_start": 10}):
        api("apply_edits", ops=[{"op": "sample", "sample": 1, **change}])
        seen.add(api("list_samples")["samples"][0]["etag"])
    assert len(seen) == 6


def test_kept_samples_are_unsaved(api):
    api("set_sample_data", sample=1, data=base64.b64encode(b"\x10\x20" * 50).decode())
    api("new_song", discard_unsaved=True, keep_samples=True)
    assert api("get_song_info")["modified"] is True
    fails(api, "UNSAVED", "new_song")


def test_humans_undo_key_takes_back_the_agents_change(tracker):
    api = tracker.start_gui()
    api("apply_edits", ops=[{"op": "cells", "pattern": 0, "cells": [[0, 1, 428, 1, 0, 0]]}])
    before = cells_of(api, 0)
    api("apply_edits", ops=[{"op": "clear_pattern", "pattern": 0}])
    tracker.keys.press("Control_L+u")
    time.sleep(0.2)
    assert cells_of(api, 0) == before
