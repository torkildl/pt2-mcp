#!/usr/bin/env python3
"""Write examples/example.mod: a short original tune with synthesised samples. The output is always the same.

Run with: uv run --project python python scripts/make-example.py [output.mod]
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from modfile import Module, Sample
from pt2_mcp.notation import note_period
from pt2_mcp.synth import looped_wave, percussion

CHORDS = {"Am": ("A-1", "A-2", 0x37), "F": ("F-1", "F-2", 0x47), "C": ("C-2", "C-3", 0x47), "G": ("G-1", "G-2", 0x47)}
MELODY = ["E-3", None, "D-3", "C-3", "A-2", None, "C-3", None, "G-3", None, "E-3", "D-3", "D-3", None, "B-2", None]


def pattern(melody: bool, drums: bool) -> dict:
    cells = {}
    for bar, chord in enumerate(CHORDS.values()):
        root, pad, arpeggio = chord
        for row in range(0, 16, 2):
            cells[bar * 16 + row, 0] = (note_period(root), 1, 0, 0)
        cells[bar * 16, 1] = (note_period(pad), 2, 0, arpeggio)
        for row in range(1, 16):
            cells[bar * 16 + row, 1] = (0, 0, 0, arpeggio)
        if drums:
            for row, sample in {0: 4, 4: 6, 8: 5, 12: 6}.items():
                cells[bar * 16 + row, 2] = (note_period("C-2"), sample, 0, 0)
    if melody:
        for i, note in enumerate(MELODY):
            if note:
                cells[i * 4, 3] = (note_period(note), 3, 0, 0)
            cells[i * 4 + 2, 3] = (0, 0, 0xA, 0x03)
    return cells


def module() -> Module:
    def tone(name: str, shape: str, length: int, volume: int) -> Sample:
        return Sample(name, looped_wave(shape, length), volume=volume, loop_start=0, loop_length=length)

    def drum(name: str, seconds: float, volume: int) -> Sample:
        data = percussion(name, seconds)
        return Sample(name, b"\0\0" + data[2:], volume=volume)

    return Module(name="pt2-mcp example", order=[0, 1, 2, 2, 1], samples=[
        tone("bass", "sawtooth", 64, 44), tone("pad", "triangle", 32, 26), tone("lead", "pulse", 32, 30),
        drum("kick", 0.25, 64), drum("snare", 0.2, 48), drum("hihat", 0.06, 26)],
        patterns={0: pattern(False, False), 1: pattern(False, True), 2: pattern(True, True)})


if __name__ == "__main__":
    pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "examples/example.mod").write_bytes(module().to_bytes())
