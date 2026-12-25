"""M2-M6: the MCP server against the real tracker, over stdio. The acceptance test of the MVP is at the end."""
import base64
import json
import os
import signal
import struct
import time

import pytest
from mcpclient import Mcp, ToolFailed
from modfile import PERIODS, parse
from pt2_mcp import client
from soundfile import iff, signed8, sine, wav


@pytest.fixture
def server(tracker):
    clients = []

    def start(**env) -> Mcp:
        clients.append(Mcp(tracker.environment(**env)))
        return clients[-1]

    yield start
    for mcp in clients:
        mcp.close()


def fails(mcp, expected: str, tool: str, /, **arguments) -> str:
    with pytest.raises(ToolFailed) as error:
        mcp(tool, **arguments)
    assert expected in str(error.value), error.value
    return str(error.value)


def test_tools_are_described(server):
    mcp = server()
    assert "Numbers:" in mcp.init["instructions"]
    tools = {tool["name"]: tool for tool in mcp.request("tools/list")["tools"]}
    wanted = """get_song_structure get_pattern list_samples get_playback_state new_song set_note set_notes set_pattern clear_pattern copy_pattern
        set_order_list set_song_title load_module save_module validate_module get_sample_info import_sample export_sample set_sample_name
        set_sample_volume set_sample_finetune set_sample_loop play_song play_pattern stop set_playback_position mute_channel solo_channel
        set_playback_tempo undo create_checkpoint list_checkpoints restore_checkpoint"""
    assert set(wanted.split()) <= set(tools)
    for name, tool in tools.items():
        assert len(tool["description"]) > 10, name
        assert "annotations" in tool
    assert tools["set_note"]["inputSchema"]["properties"]["row"]["maximum"] == 63
    assert tools["get_pattern"]["annotations"]["readOnlyHint"] is True


def test_no_tracker_restart_and_several_trackers(server, tracker):
    mcp = server()
    assert "PT2_MCP=1" in fails(mcp, "No running tracker found", "get_song_structure")
    tracker.start_api()
    assert mcp("get_song_structure")["order"] == [0]
    mcp("set_song_title", title="first")
    tracker.proc.kill()
    tracker.proc.wait()
    fails(mcp, "No running tracker found", "get_song_structure")
    tracker.start_api()
    assert mcp("get_song_structure")["title"] == ""
    mcp("set_song_title", title="second")
    tracker.start_api()
    fails(mcp, "Several trackers", "get_song_structure")
    only = server(PT2_MCP_SOCKET=str(tracker.socket_path))
    assert only("get_song_structure")["title"] == ""


def test_nothing_is_remembered_across_a_restart(server, tracker):
    """What was seen in the old tracker must not make the new, empty one look changed."""
    tracker.start_api()
    mcp = server()
    mcp("set_note", pattern=0, row=0, channel=1, note="C-2")
    mcp("set_order_list", order=[0, 0])
    tracker.proc.kill()
    tracker.proc.wait()
    tracker.start_api()
    mcp("set_note", pattern=0, row=0, channel=1, note="D-2")
    mcp("set_order_list", order=[0, 0, 0])


def test_frozen_tracker_times_out(server, tracker):
    mcp = server()
    tracker.start_api()
    tracker.proc.send_signal(signal.SIGSTOP)
    started = time.monotonic()
    fails(mcp, "did not answer in time", "get_song_structure")
    assert time.monotonic() - started < 15
    tracker.proc.send_signal(signal.SIGCONT)
    assert mcp("get_song_structure")["length"] == 1


def test_invalid_arguments(server, tracker):
    tracker.start_api()
    mcp = server()
    fails(mcp, "row", "set_note", pattern=0, row=64, channel=1, note="C-2")
    fails(mcp, "channel", "set_note", pattern=0, row=0, channel=0, note="C-2")
    fails(mcp, "H-2", "set_note", pattern=0, row=0, channel=1, note="H-2")
    fails(mcp, "not both", "set_note", pattern=0, row=0, channel=1, note="C-2", period=428)
    fails(mcp, "nothing to change", "set_note", pattern=0, row=0, channel=1)
    fails(mcp, "36 standard periods", "set_note", pattern=0, row=0, channel=1, period=427)
    fails(mcp, "twice", "set_notes", cells=[{"pattern": 0, "row": 0, "channel": 1, "note": "C-2"}] * 2)
    fails(mcp, "extra", "set_notes", cells=[{"pattern": 0, "row": 0, "channel": 1, "note": "C-2", "volume": 5}])
    fails(mcp, "row 3, channel 2", "set_pattern", pattern=0, text="03 | --- 00 000 | X-1 00 000 | --- 00 000 | --- 00 000")
    fails(mcp, "title", "set_song_title", title="x" * 21)
    fails(mcp, "ASCII", "set_song_title", title="blåbær")
    fails(mcp, "Permitted:", "save_module", path="/etc/x.mod")
    fails(mcp, "past the end", "set_sample_loop", sample=1, loop_start=0, loop_length=100)
    assert mcp("get_song_structure")["patterns_with_content"] == [] and mcp("get_song_structure")["unsaved_changes"] is False


def test_editing_details(server, tracker):
    api = tracker.start_api()
    mcp = server()
    mcp("set_note", pattern=0, row=0, channel=1, note="C-2", sample=1, effect="C40")
    mcp("set_note", pattern=0, row=0, channel=1, effect="000")
    assert mcp("get_pattern", patterns=[0])["patterns"][0]["text"] == "00 | C-2 01 000 | --- 00 000 | --- 00 000 | --- 00 000"
    mcp("set_note", pattern=0, row=0, channel=1, note="---", sample=0)
    assert mcp("get_pattern", patterns=[0])["patterns"][0]["text"] == ""
    result = mcp("set_note", pattern=1, row=0, channel=4, period=113, effect="D64")
    assert result["patterns_not_saved"] == [1] and "decimal" in result["warnings"][0]
    report = mcp("validate_module")
    assert report["valid"] is False and "would not be saved" in report["problems"][0]
    mcp("copy_pattern", from_pattern=1, to_pattern=2)
    mcp("set_order_list", order=[0, 1, 2])
    mcp("clear_pattern", pattern=1)
    assert [p["text"] != "" for p in mcp("get_pattern", patterns=[1, 2])["patterns"]] == [False, True]
    assert mcp("undo")["undone"] == "clear_pattern"
    assert api("get_pattern", patterns=[1])["patterns"][0]["cells"][3] == [113, 0, 13, 0x64]


def test_changes_by_others_are_noticed(server, tracker):
    """Another client stands in for the human here; test_api_edit.py does the same with real key presses."""
    human = tracker.start_api()
    mcp = server()

    def human_writes(pattern: int, row: int) -> None:
        human("apply_edits", ops=[{"op": "cells", "pattern": pattern, "cells": [[row, 4, 428, 9, 0, 0]]}])

    mcp("set_note", pattern=0, row=0, channel=1, note="C-2")
    mcp("set_note", pattern=0, row=1, channel=1, note="D-2")  # our own changes are no conflict
    human_writes(0, 5)
    fails(mcp, "pattern 0", "set_pattern", pattern=0, text="")
    mcp("get_song_structure")
    fails(mcp, "pattern 0", "clear_pattern", pattern=0)  # the overview does not count as having read the pattern
    assert "05 |" in mcp("get_pattern", patterns=[0])["patterns"][0]["text"]
    mcp("clear_pattern", pattern=0)

    human_writes(7, 0)
    fails(mcp, "pattern 7", "copy_pattern", from_pattern=0, to_pattern=7)  # never read, not empty
    mark = mcp("create_checkpoint", label="mark")["id"]
    fails(mcp, "Nothing was done", "restore_checkpoint", id=mark)  # pattern 7 was changed behind our back
    fails(mcp, "Nothing was done", "undo")
    mcp("get_song_structure")
    human("apply_edits", ops=[{"op": "title", "title": "mine"}, {"op": "sample", "sample": 2, "name": "mine"}])
    fails(mcp, "structure", "set_order_list", order=[0, 7])
    fails(mcp, "sample 2", "synthesize_sample", sample=2, kind="sine")
    fails(mcp, "sample 2", "set_sample_volume", sample=2, volume=1)
    mcp("list_samples")
    assert mcp("set_sample_volume", sample=2, volume=1)["volume"] == 1
    fails(mcp, "Nothing was done", "restore_checkpoint", id=mark)
    mcp("get_song_structure")
    assert mcp("restore_checkpoint", id=mark)["title"] == ""


def test_two_agents(server, tracker):
    tracker.start_api()
    first, second = server(), server()
    first("set_note", pattern=0, row=0, channel=1, note="C-2")
    fails(second, "pattern 0", "set_note", pattern=0, row=0, channel=1, note="D-2")
    second("get_pattern", patterns=[0])
    second("set_note", pattern=0, row=1, channel=1, note="D-2")
    fails(first, "pattern 0", "set_note", pattern=0, row=2, channel=1, note="E-2")
    first("get_pattern", patterns=[0])
    first("set_note", pattern=0, row=2, channel=1, note="E-2")
    assert first("get_pattern", patterns=[0])["patterns"][0]["text"].count("\n") == 2


# --- the definition of a working MVP ---


def pattern(rows: dict[int, list[str]]) -> str:
    return "\n".join(f"{row:02d} | " + " | ".join(cells) for row, cells in rows.items())


REST = "--- 00 000"


ROW = "00 | {} 01 000 | --- 00 000 | --- 00 000 | --- 00 000"


@pytest.mark.parametrize("harmless", ["get_pattern", "validate_module", "analyze_pattern", "analyze_song", "get_song_structure"])
def test_only_what_was_shown_counts_as_read(server, tracker, harmless):
    """The other client's pattern must be read, all of it, before it can be overwritten."""
    tracker.start_api()
    human, agent = server(), server()
    human("set_pattern", pattern=3, text=ROW.format("C-2"))
    arguments = {"get_pattern": {"patterns": [3], "last_row": 62}, "analyze_pattern": {"pattern": 3}}.get(harmless, {})
    agent(harmless, **arguments)
    fails(agent, "have not read", "set_pattern", pattern=3, text=ROW.format("D-2"))
    agent("get_pattern", patterns=[3])
    agent("set_pattern", pattern=3, text=ROW.format("D-2"))


def test_edits_do_not_count_as_reading_the_rest(server, tracker):
    tracker.start_api()
    human, agent = server(), server()
    human("set_order_list", order=[3, 3])
    human("synthesize_sample", sample=5, kind="sine")
    agent("set_note", pattern=7, row=0, channel=1, note="C-2", effect="C10")  # looks up the song's length to check the effect
    fails(agent, "have not read", "set_order_list", order=[0])
    agent("set_sample_name", sample=1, name="mine")  # answers with the sample's settings
    agent("get_sample_info", sample=1)
    fails(agent, "have not read", "synthesize_sample", sample=5, kind="kick")
    agent("get_sample_info", sample=5)
    agent("synthesize_sample", sample=5, kind="kick")


def test_song_must_be_looked_at_before_it_is_taken_back(server, tracker):
    tracker.start_api()
    human, agent = server(), server()
    checkpoint = agent("create_checkpoint", label="start")["id"]
    human("set_note", pattern=0, row=0, channel=1, note="C-2")
    fails(agent, "get_song_structure first", "restore_checkpoint", id=checkpoint)
    fails(agent, "get_song_structure first", "undo")
    agent("get_song_structure")
    human("set_note", pattern=0, row=1, channel=1, note="C-2")
    fails(agent, "Nothing was done", "restore_checkpoint", id=checkpoint)
    agent("get_song_structure")
    assert agent("restore_checkpoint", id=checkpoint)["patterns_with_content"] == []


def test_unknown_arguments_are_refused(server, tracker):
    """The SDK would drop them: clear_pattern(channel=2) emptied the whole pattern."""
    mcp = server()
    for tool in mcp.request("tools/list")["tools"]:
        assert tool["inputSchema"].get("additionalProperties") is False, tool["name"]
        fails(mcp, "no_such_argument", tool["name"], no_such_argument=1)
        for name, schema in tool["inputSchema"]["properties"].items():
            described = "description" in schema or any("description" in option for option in schema.get("anyOf", []))
            assert described or name in ("name", "title", "volume", "finetune", "id", "muted", "cells"), (tool["name"], name)


def test_discarding_only_what_was_seen(server, tracker):
    tracker.start_api()
    human, agent = server(), server()
    human("set_note", pattern=0, row=0, channel=1, note="C-2")
    fails(agent, "unsaved changes", "new_song")
    agent("get_song_structure")
    human("set_note", pattern=8, row=0, channel=1, note="C-2")
    fails(agent, "Nothing was done", "new_song", discard_unsaved=True)
    agent("get_song_structure")
    agent("new_song", discard_unsaved=True)
    path = str(tracker.files / "a.mod")
    agent("save_module", path=path)
    server()("load_module", path=path, discard_unsaved=True)  # nothing is unsaved, so nothing needs to be read first


def test_reading_some_rows(server, tracker):
    tracker.start_api()
    mcp = server()
    mcp("set_note", pattern=4, row=50, channel=1, note="C-2")
    assert mcp("get_pattern", patterns=[4], last_row=15)["patterns"] == [{"pattern": 4, "text": "", "other_rows_with_content": 1}]
    fails(mcp, "first_row", "get_pattern", patterns=[4], first_row=10, last_row=0)
    fails(mcp, "at most 4", "get_pattern", patterns=[0, 1, 2, 3, 4])


def test_timed_out_edit(tracker, monkeypatch):
    """It may be carried out later. Then nothing may be overwritten before the agent has looked again."""
    api = tracker.start_api()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tracker.runtime))
    agent = client.Tracker()
    agent.remember(agent.call("get_song_info"))
    expect = agent.expect(structure=True)
    tracker.proc.send_signal(signal.SIGSTOP)  # after the check of the connection, before the edit
    with pytest.raises(client.TrackerError, match="may still have been made"):
        agent.call("apply_edits", ops=[{"op": "title", "title": "late"}], expect=expect)
    tracker.proc.send_signal(signal.SIGCONT)
    time.sleep(0.3)
    assert api("get_song_info")["title"] == "late"
    with pytest.raises(client.TrackerError, match="changed since it was read"):
        agent.call("apply_edits", ops=[{"op": "order", "order": [0, 0]}], expect=agent.expect(structure=True))
    agent.remember(agent.call("get_song_info"))
    assert agent.call("apply_edits", ops=[{"op": "order", "order": [0, 0]}], expect=agent.expect(structure=True))["changed"]


def test_every_remaining_tool(server, tracker):
    """Those that the other tests do not use, or only to be refused."""
    api = tracker.start_api()
    mcp = server()
    square = mcp("synthesize_sample", sample=1, kind="square")
    assert square["looped"] and square["loop_length"] == 32
    data = base64.b64decode(api("get_sample_data", sample=1)["data"])
    assert sum(b < 128 for b in data) == 16, "a square wave is high half of the time"
    off = mcp("set_sample_loop", sample=1, loop_length=0)
    assert not off["looped"] and (off["loop_start"], off["loop_length"]) == (0, 2)
    assert mcp("set_sample_loop", sample=1, loop_start=8, loop_length=16)["looped"]
    fails(mcp, "loop_length", "set_sample_loop", sample=1)
    assert mcp("set_sample_finetune", sample=1, finetune=-3)["finetune"] == -3
    assert mcp("get_sample_info", sample=1)["finetune"] == -3
    mcp("export_sample", sample=1, path=str(tracker.files / "x.wav"))
    fails(mcp, "exists already", "export_sample", sample=1, path=str(tracker.files / "x.wav"))
    imported = mcp("import_sample", sample=2, path=str(tracker.files / "x.wav"))
    assert imported["original_pitch_note"] == "C-3" and imported["loop_start"] == 8
    (tracker.files / "fast.wav").write_bytes(wav(struct.pack("<2000h", *[0, 9000] * 1000), rate=44100, bits=16))
    assert mcp("import_sample", sample=3, path=str(tracker.files / "fast.wav"), downsample=False)["original_pitch_note"] is None

    mcp("set_notes", cells=[{"pattern": 9, "row": 0, "channel": 1, "note": "C-2", "sample": 7}])
    fails(mcp, "[9]", "save_module", path=str(tracker.files / "a.mod"))
    mcp("save_module", path=str(tracker.files / "a.mod"), allow_pattern_loss=True)
    mcp("set_order_list", order=[9, 9])
    assert "Sample 7 is used but empty" in mcp("validate_module")["problems"][0]

    assert mcp("play_pattern", pattern=5, row=60)["pattern"] == 5
    assert mcp("solo_channel", channel=3)["muted"] == [True, True, False, True]
    assert mcp("solo_channel")["muted"] == [False] * 4
    state = mcp("set_playback_tempo", tempo=200, speed=3)
    assert (state["tempo"], state["speed"]) == (200, 3)
    mcp("stop")
    mcp("set_playback_tempo", tempo=32, speed=31)  # slow, so that the row can be observed
    assert mcp("play_song", position=1, row=20)["position"] == 1
    assert mcp("get_playback_state")["row"] in (20, 21)
    mcp("stop")
    state = mcp("set_playback_position", pattern=5, row=7)
    assert (state["pattern"], state["row"], state["playing"]) == (5, 7, False)

    first, second = (mcp("create_checkpoint", label=label)["id"] for label in ("one", "two"))
    mcp("delete_checkpoint", id=first)
    assert mcp("list_checkpoints")["checkpoints"] == [{"id": second, "label": "two"}]
    mcp("get_song_structure")
    assert mcp("new_song", discard_unsaved=True, keep_samples=True)["samples_used"] == 3
    assert mcp("new_song", discard_unsaved=True)["samples_used"] == 0
    mcp("set_song_title", title="x")
    api("apply_edits", ops=[{"op": "cells", "pattern": 0, "cells": [[0, 1, 0, 0, 15, 1]]}])
    once = mcp("render_wav", path=str(tracker.files / "1.wav"))["seconds"]
    assert mcp("render_wav", path=str(tracker.files / "2.wav"), loops=1, fade_seconds=1)["seconds"] == pytest.approx(2 * once, abs=0.2)


def test_doubtful_effects_are_reported(server, tracker):
    tracker.start_api()
    mcp = server()
    mcp("synthesize_sample", sample=1, kind="sine")
    row = "{} | {} | --- 00 000 | --- 00 000 | {}"
    text = "\n".join([row.format("00", "C-2 01 300", "--- 00 000"), row.format("08", "C-2 01 ED8", "--- 00 000"), row.format("20", "--- 00 F03", "--- 00 000"),
                      row.format("40", "--- 00 EE1", "--- 00 D00")])
    assert any("first row after the jump is skipped" in w for w in mcp("set_pattern", pattern=0, text=text)["warnings"])
    warnings = "\n".join(mcp("validate_module")["warnings"])
    for expected in ("row 0, channel 1: 3xx only slides", "row 8, channel 1: ED8 waits", "row 40: EEx", "second time it starts at 3. Put F06"):
        assert expected in warnings, (expected, warnings)


def test_mvp_scenario(server, tracker):
    """The twelve steps of the owner's definition, all through MCP, with a window and a keyboard for the human part."""
    files = tracker.files
    (files / "bass.wav").write_bytes(wav(bytes(b ^ 0x80 for b in signed8(sine(8000, 64))), loop=(0, 6400)))
    (files / "lead.wav").write_bytes(wav(struct.pack("<20000h", *(round(v * 20000) for v in sine(20000, 85))), rate=44100, bits=16))
    (files / "hit.iff").write_bytes(iff(signed8([v * (1 - i / 3000) for i, v in enumerate(sine(3000, 30))])))
    api = tracker.start_gui()  # api is only used to check, never to change
    mcp = server()

    # 1-2. connect and inspect; the human has already entered something
    tracker.keys.press("space", "q", "space")
    assert mcp("get_tracker_status")["tracker"]["tracker"] == "1.95"
    before = mcp("get_song_structure")
    assert before["unsaved_changes"] and before["patterns_with_content"] == [0]

    # 3. a new song without losing the human's work
    fails(mcp, "save_module", "new_song")
    mcp("save_module", path=str(files / "human.mod"))
    assert mcp("new_song")["patterns_with_content"] == []

    # 4. three samples
    assert mcp("import_sample", sample=1, path=str(files / "bass.wav"))["looped"] is True
    lead = mcp("import_sample", sample=2, path=str(files / "lead.wav"))
    assert (lead["length"], lead["sample_rate"]) == (10000, 22050) and lead["original_pitch_note"]
    mcp("import_sample", sample=3, path=str(files / "hit.iff"))
    mcp("set_sample_name", sample=3, name="hit")
    mcp("set_sample_volume", sample=2, volume=48)
    mcp("set_sample_finetune", sample=2, finetune=-1)

    # 5. several patterns with batch editing
    verse = pattern({row: [f"C-{1 + row // 32} 01 000", "G-2 02 C30" if row % 16 == 0 else REST, "C-2 03 000" if row % 8 == 4 else REST, REST]
                     for row in range(0, 64, 4)})
    assert mcp("set_pattern", pattern=0, text=verse)["changed"]
    mcp("copy_pattern", from_pattern=0, to_pattern=1)
    mcp("set_notes", cells=[{"pattern": p, "row": r, "channel": 4, "note": "E-3", "sample": 2, "effect": "A04"} for p in (1, 2) for r in range(0, 64, 8)])
    mcp("set_notes", cells=[{"pattern": 0, "row": 0, "channel": 4, "effect": "F05"}])

    # 6. arrangement
    mcp("set_song_title", title="mvp")
    order = [0, 1, 0, 2]
    mcp("set_order_list", order=order)
    assert mcp("validate_module")["valid"] is True

    # 7-8. play and stop
    assert mcp("play_song")["playing"] is True
    fails(mcp, "Call stop first", "save_module", path=str(files / "early.mod"))
    assert mcp("set_note", pattern=2, row=1, channel=3, effect="C20")["changed"], "patterns can be changed while the song plays"
    mcp("undo")
    time.sleep(0.8)
    state = mcp("get_playback_state")
    assert state["row"] > 0 and state["speed"] == 5
    assert mcp("stop")["playing"] is False

    # 9. read back
    assert mcp("get_pattern", patterns=[0])["patterns"][0]["text"].splitlines()[1:] == verse.splitlines()[1:]

    # 10. save, checked by the independent parser
    path = files / "mvp.mod"
    mcp("save_module", path=str(path))
    fails(mcp, "exists already", "save_module", path=str(path))
    module = parse(path.read_bytes())
    assert (module.name, module.order, sorted(module.patterns)) == ("mvp", order, [0, 1, 2])
    assert module.patterns[0][0, 0] == (PERIODS[0], 1, 0, 0) and module.patterns[0][0, 3] == (0, 0, 15, 5)
    assert module.patterns[2][8, 3] == (PERIODS[28], 2, 10, 4)
    assert [(s.name, len(s.data), s.volume, s.finetune) for s in module.samples[:3]] == [("bass", 8000, 64, 0), ("lead", 10000, 48, 15), ("hit", 3000, 64, 0)]
    assert (module.samples[0].loop_start, module.samples[0].loop_length) == (0, 6400)

    # 11. reload and compare
    saved = api("get_song_info"), api("list_samples"), api("get_pattern", patterns=[0, 1, 2])
    mcp("new_song")
    assert mcp("load_module", path=str(path))["title"] == "mvp"
    assert (api("get_song_info"), api("list_samples"), api("get_pattern", patterns=[0, 1, 2])) == saved

    # 12. the human goes on in the window
    tracker.keys.press("space", "Down", "w", "space")
    assert mcp("get_song_structure")["unsaved_changes"] is True
    assert mcp("get_pattern", patterns=[0])["patterns"][0]["text"] != verse
    assert parse((files / "human.mod").read_bytes()).patterns
    tracker.assert_healthy()


def test_nothing_but_protocol_on_stdout(tracker, tmp_path):
    log = (tmp_path / "stderr").open("w+")
    mcp = Mcp(tracker.environment(), stderr=log)
    with pytest.raises(ToolFailed):
        mcp("get_song_structure")
    mcp.close()
    log.close()
    assert json.loads(json.dumps(mcp.init))["serverInfo"]["name"] == "pt2-mcp"
    assert os.path.exists(tmp_path / "stderr")


def test_reminder_that_a_loop_goes_on(server, tracker):
    tracker.start_api()
    mcp = server()
    checkpoint = mcp("create_checkpoint", label="before")["id"]
    mcp("play_pattern", pattern=0)
    mcp("set_note", pattern=0, row=0, channel=1, note="C-2")
    assert "Only pattern 0 is playing" in mcp("undo")["still_looping"]
    assert "Only pattern 0 is playing" in mcp("restore_checkpoint", id=checkpoint)["still_looping"]
    for player in ("play_song", "stop"):
        mcp(player)
        mcp("set_note", pattern=0, row=0, channel=1, note="C-2")
        assert "still_looping" not in mcp("undo")
