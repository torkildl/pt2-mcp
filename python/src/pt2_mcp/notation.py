"""Conversion between the tracker's numbers and the text agents read and write.

A cell is written "C-2 01 C40": note, sample in decimal (01-31, 00 = none), then effect command and
parameter in hex. An empty cell is "--- 00 000".
"""

from __future__ import annotations

import re

ROWS, CHANNELS = 64, 4
PERIODS = [856, 808, 762, 720, 678, 640, 604, 570, 538, 508, 480, 453,
           428, 404, 381, 360, 339, 320, 302, 285, 269, 254, 240, 226,
           214, 202, 190, 180, 170, 160, 151, 143, 135, 127, 120, 113]
NAMES = ["C-", "C#", "D-", "D#", "E-", "F-", "F#", "G-", "G#", "A-", "A#", "B-"]
NO_NOTE = "---"
NOTE_PATTERN = re.compile(r"([A-Ga-g])([-#b]?)([1-3])")
STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def note_name(period: int) -> str:
    """856 -> "C-1". Periods outside the table, which loaded modules may contain, become "?" and the number."""
    if period == 0:
        return NO_NOTE
    if period not in PERIODS:
        return f"?{period}"
    index = PERIODS.index(period)
    return f"{NAMES[index % 12]}{index // 12 + 1}"


def note_period(note: str) -> int:
    """"C-2", "C2", "C#2" or "Db2" -> period, "---" -> 0."""
    if note.strip() in (NO_NOTE, "..."):
        return 0
    if note.strip().startswith("?"):
        raise ValueError(f"{note!r} is not a note that can be written. It stands for a pitch outside the 36 notes, from a loaded file: "
                         "change the other cells with set_notes, or choose a note from C-1 to B-3")
    match = NOTE_PATTERN.fullmatch(note.strip())
    if match:
        index = STEPS[match[1].upper()] + {"#": 1, "b": -1}.get(match[2], 0) + 12 * (int(match[3]) - 1)
        if 0 <= index < 36:
            return PERIODS[index]
    raise ValueError(f"{note!r} is not a note. Notes go from C-1 to B-3, for example C-2, F#2 or Bb1; {NO_NOTE} is no note")


def effect_text(command: int, param: int) -> str:
    return f"{command:X}{param:02X}"


def parse_effect(effect: str) -> tuple[int, int]:
    """"C40" -> (12, 64)."""
    if not re.fullmatch(r"[0-9A-Fa-f]{3}", effect.strip()):
        raise ValueError(f"{effect!r} is not an effect. Write three hex digits: the command and two digits of parameter, "
                         "for example C40 (volume 64) or 000 (none)")
    value = int(effect, 16)
    return value >> 8, value & 0xFF


def cell_text(cell: list[int]) -> str:
    period, sample, command, param = cell
    return f"{note_name(period)} {sample:02d} {effect_text(command, param)}"


def parse_cell(text: str) -> list[int]:
    parts = text.split()
    if len(parts) != 3 or not parts[1].isdecimal() or int(parts[1]) > 31:
        raise ValueError(f"{text.strip()!r} is not a cell. Write note, sample 00-31 and effect, for example 'C-2 01 C40'")
    return [note_period(parts[0]), int(parts[1]), *parse_effect(parts[2])]


def pattern_text(cells: list[list[int]], first_row: int = 0, last_row: int = ROWS - 1) -> str:
    """The non-empty rows, one per line: "00 | C-2 01 C40 | --- 00 000 | --- 00 000 | --- 00 000"."""
    lines = []
    for row in range(first_row, last_row + 1):
        content = cells[row * CHANNELS:(row + 1) * CHANNELS]
        if any(any(cell) for cell in content):
            lines.append(f"{row:02d} | " + " | ".join(cell_text(cell) for cell in content))
    return "\n".join(lines)


def parse_pattern(text: str) -> list[list[int]]:
    """The reverse of pattern_text(): a list of [row, channel, period, sample, command, param] for the non-empty cells."""
    result, seen = [], set()
    for line in text.splitlines():
        if not line.strip():
            continue
        row_text, *cells = line.split("|")
        if not row_text.strip().isdecimal() or int(row_text) >= ROWS:
            raise ValueError(f"line {line!r} must start with a row number from 0 to 63 followed by |")
        row = int(row_text)
        if len(cells) != CHANNELS:
            raise ValueError(f"row {row} has {len(cells)} channels, not 4")
        if row in seen:
            raise ValueError(f"row {row} is given twice")
        seen.add(row)
        for channel, cell in enumerate(cells, start=1):
            try:
                values = parse_cell(cell)
            except ValueError as error:
                raise ValueError(f"row {row}, channel {channel}: {error}") from None
            if any(values):
                result.append([row, channel, *values])
    return result
