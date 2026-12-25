"""What the ProTracker effects do, and which uses are probably mistakes. Checked against src/pt2_replayer.c."""

from __future__ import annotations

EFFECTS: dict[str, tuple[str, str]] = {
    "0xy": ("Arpeggio", "Cycles each tick between the note, x semitones up and y semitones up. 047 is a major chord, 037 minor. 000 is no effect."),
    "1xx": ("Slide up", "Raises the pitch by xx period units every tick except the first, at most to B-3. 100 does nothing: there is no memory."),
    "2xx": ("Slide down", "Lowers the pitch by xx period units every tick except the first, at most to C-1. 200 does nothing."),
    "3xx": ("Tone portamento", "Slides from the current pitch towards the note in this cell with speed xx. 300 continues. The note is not restarted, so nothing is heard if no note is sounding."),
    "4xy": ("Vibrato", "Speed x, depth y. 0 keeps the previous value."),
    "5xy": ("Tone portamento + volume slide", "Continues 3xx and slides the volume as Axy."),
    "6xy": ("Vibrato + volume slide", "Continues 4xy and slides the volume as Axy."),
    "7xy": ("Tremolo", "Volume vibrato with speed x and depth y. 0 keeps the previous value."),
    "8xx": ("Not used", "No effect in ProTracker."),
    "9xx": ("Sample offset", "Starts the sample xx * 256 bytes in. Needs a note in the same cell. 900 uses the previous offset."),
    "Axy": ("Volume slide", "Up by x or down by y every tick except the first. Use only one of them. A00 does nothing: there is no memory."),
    "Bxx": ("Position jump", "Continues at song position xx (hex) after this row."),
    "Cxx": ("Set volume", "00 to 40 hex (0-64)."),
    "Dxx": ("Pattern break", "Continues at row xx of the next position. The row is written in DECIMAL digits: D32 is row 32."),
    "E0x": ("Filter", "E00 turns the Amiga low-pass filter on, E01 off."),
    "E1x": ("Fine slide up", "Raises the pitch by x once."),
    "E2x": ("Fine slide down", "Lowers the pitch by x once."),
    "E3x": ("Glissando", "E31 makes 3xx move in semitones, E30 smoothly."),
    "E4x": ("Vibrato waveform", "0 sine, 1 ramp down, 2 square; add 4 to keep the phase at new notes."),
    "E5x": ("Set finetune", "Overrides the sample's finetune until the next sample number: 0-7, 8-F = -8 to -1."),
    "E6x": ("Pattern loop", "E60 marks the start, E6x jumps back to it x times. Per channel. The start is remembered in later patterns too, so give every loop its own E60."),
    "E7x": ("Tremolo waveform", "As E4x."),
    "E8x": ("Karplus-Strong", "Off by default. When enabled it permanently alters the sample data."),
    "E9x": ("Retrigger", "Restarts the note every x ticks."),
    "EAx": ("Fine volume up", "Raises the volume by x once."),
    "EBx": ("Fine volume down", "Lowers the volume by x once."),
    "ECx": ("Note cut", "Silences the note after x ticks."),
    "EDx": ("Note delay", "Starts the note after x ticks. x must be less than the speed."),
    "EEx": ("Pattern delay", "Holds this row for x more times its length. Not in the same row as Bxx, Dxx or E6x: the row jumped to is skipped, or the loop never ends."),
    "EFx": ("Invert loop", "Permanently alters the sample data inside its loop, with speed x."),
    "Fxx": ("Speed or tempo", "01-1F: ticks per row (default 6). 20-FF: tempo in BPM (default 125 = 7D). F00 stops the song."),
}


def reference(effect: str | None = None) -> list[dict[str, str]]:
    """All effects, or the one that a three-digit effect such as "C40" or "E93" uses."""
    items = [{"effect": code, "name": name, "description": text} for code, (name, text) in EFFECTS.items()]
    if effect is None:
        return items
    wanted = effect.strip().upper()
    size = 2 if wanted.startswith("E") and len(wanted) > 1 else 1
    found = [item for item in items if wanted and item["effect"][:size] == wanted[:size]]
    if not found:
        raise ValueError(f"{effect!r} is not an effect. The first digit is 0-9 or A-F")
    return found


def warning(command: int, param: int, song_length: int) -> str | None:
    """A likely mistake in this effect, or None. Everything mentioned here can still be stored in a module."""
    text = f"{command:X}{param:02X}"
    high, low = param >> 4, param & 15
    if command == 0x8:
        return f"{text} has no effect in ProTracker"
    if command == 0xB and param & 127 >= song_length:
        return f"{text} jumps past the end of the song ({song_length} positions), which restarts it from position 0"
    if command == 0xC and param > 0x40:
        return f"{text} is above the highest volume, C40"
    if command == 0xD and (low > 9 or high * 10 + low > 63):
        return f"{text} is not a row number: the parameter is decimal, 00 to 63. It will go to row 0"
    if command == 0xF and param == 0:
        return "F00 stops the song"
    if command == 0xE and high == 0xF and low:
        return f"{text} permanently alters the sample data while playing"
    if command == 0xE and high == 0x8:
        return f"{text} does nothing by default, and alters the sample data if the user has enabled it"
    if command == 0xA and high and low:
        return f"{text} has both an upward and a downward slide; only the upward one is used"
    return None


def row_warning(effects: list[tuple[int, int]]) -> str | None:
    """A likely mistake in the combination of the effects of one row, in all channels."""
    kinds = {f"E{param >> 4:X}" if command == 0xE else f"{command:X}" for command, param in effects if command != 0xE or param & 15}
    if "EE" not in kinds:
        return None
    if kinds & {"B", "D"}:
        return "EEx in the same row as Bxx or Dxx: the first row after the jump is skipped"
    if "E6" in kinds:
        return "EEx in the same row as E6x: the pattern loop is counted wrongly and may never end"
    return None
