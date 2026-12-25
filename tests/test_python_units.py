"""Pure Python parts: notation, effects, synthesis."""
import pytest
from pt2_mcp import client, effects, notation, synth


def test_all_notes_round_trip():
    names = [notation.note_name(p) for p in notation.PERIODS]
    assert len(set(names)) == 36 and names[0] == "C-1" and names[-1] == "B-3"
    assert [notation.note_period(n) for n in names] == notation.PERIODS
    assert notation.note_period("Db2") == notation.note_period("c#2")
    assert notation.note_period("C2") == notation.note_period("C-2") == 428
    assert notation.note_period("---") == 0 and notation.note_name(999) == "?999"


@pytest.mark.parametrize("note", ["", "H-2", "C-0", "C-4", "Cb1", "B#3", "C-22", "?999", "2"])
def test_bad_notes(note):
    with pytest.raises(ValueError, match="is not a note"):
        notation.note_period(note)


def test_pattern_round_trip():
    cells = [[0, 0, 0, 0] for _ in range(256)]
    for i in range(0, 256, 3):
        cells[i] = [notation.PERIODS[i % 36], i % 32, i % 16, i]
    text = notation.pattern_text(cells)
    back = [[0, 0, 0, 0] for _ in range(256)]
    for row, channel, *values in notation.parse_pattern(text):
        back[row * 4 + channel - 1] = values
    assert back == cells
    assert notation.pattern_text(cells, 5, 5).startswith("05 | ") and "\n" not in notation.pattern_text(cells, 5, 5)
    assert notation.parse_pattern("") == []


@pytest.mark.parametrize(("text", "message"), [
    ("64 | --- 00 000 | --- 00 000 | --- 00 000 | --- 00 000", "row number"),
    ("00 | --- 00 000", "1 channels"),
    ("00 | --- 00 000 | --- 00 000 | --- 00 000 | C-9 00 000", "row 0, channel 4"),
    ("00 | --- 00 000 | --- 32 000 | --- 00 000 | --- 00 000", "row 0, channel 2"),
    ("00 | --- 00 0G0 | --- 00 000 | --- 00 000 | --- 00 000", "hex digits"),
    ("\n".join(["01 | --- 00 000 | --- 00 000 | --- 00 000 | --- 00 000"] * 2), "twice"),
])
def test_bad_patterns(text, message):
    with pytest.raises(ValueError, match=message):
        notation.parse_pattern(text)


def test_effects():
    assert {code[0] for code in effects.EFFECTS} == set("0123456789ABCDEF")
    assert {code[1] for code in effects.EFFECTS if code[0] == "E"} == set("0123456789ABCDEF")
    texts = {code: text for code, (_, text) in effects.EFFECTS.items()}
    assert "D32 is row 32" in texts["Dxx"] and "Speed x, depth y" in texts["4xy"] and "E0x" in texts
    assert effects.warning(11, 0x81, 4) is None and effects.warning(11, 0x84, 4)  # the jump counts modulo 128
    assert effects.reference("C40")[0]["name"] == "Set volume"
    assert effects.reference("e93")[0]["effect"] == "E9x"
    assert len(effects.reference()) == 31
    for command, param in [(13, 0x64), (13, 0x1A), (11, 4), (12, 65), (8, 1), (15, 0), (14, 0xF1)]:
        assert effects.warning(command, param, 4)
    for command, param in [(0, 0), (13, 0x63), (11, 3), (12, 64), (15, 6), (14, 0x61), (10, 0x0F)]:
        assert effects.warning(command, param, 4) is None


def test_synthesis_is_deterministic_and_in_range():
    for shape in synth.CYCLES:
        data = synth.looped_wave(shape)
        assert len(data) == 32 and 127 in data
    for kind in synth.NOISES:
        data = synth.percussion(kind, 0.1)
        assert data == synth.percussion(kind, 0.1) and len(data) % 2 == 0 and len(set(data)) > 20
        assert len(synth.percussion(kind, 5)) <= synth.MAX_LENGTH


def test_where_trackers_are_looked_for(monkeypatch):
    """Codex starts servers without XDG_RUNTIME_DIR, although the tracker has it."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/somewhere")
    assert [str(p) for p in client.socket_directories()] == ["/somewhere/pt2-mcp"]
    monkeypatch.delenv("XDG_RUNTIME_DIR")
    monkeypatch.setattr("os.getuid", lambda: 1234)
    assert [str(p) for p in client.socket_directories()] == ["/run/user/1234/pt2-mcp", "/tmp/pt2-mcp-1234"]


def test_row_warnings():
    for bad in ([(14, 0xE1), (13, 0)], [(11, 2), (14, 0xE3)], [(14, 0x62), (14, 0xE1)]):
        assert effects.row_warning([*bad, (0, 0)])
    for fine in ([(14, 0xE1), (12, 3)], [(14, 0xE0), (13, 0)], [(13, 0), (14, 0x62)]):
        assert effects.row_warning([*fine, (0, 0)]) is None
