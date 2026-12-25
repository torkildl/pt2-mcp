"""Tiny, independent MOD writer/reader. Used as a test oracle, so it must not share code with the tracker."""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

PERIODS = [856, 808, 762, 720, 678, 640, 604, 570, 538, 508, 480, 453,
           428, 404, 381, 360, 339, 320, 302, 285, 269, 254, 240, 226,
           214, 202, 190, 180, 170, 160, 151, 143, 135, 127, 120, 113]
Cell = tuple[int, int, int, int]  # period, sample, command, param


@dataclass
class Sample:
    name: str = ""
    data: bytes = b""
    finetune: int = 0
    volume: int = 64
    loop_start: int = 0
    loop_length: int = 2


@dataclass
class Module:
    name: str = "test"
    order: list[int] = field(default_factory=lambda: [0])
    patterns: dict[int, dict[tuple[int, int], Cell]] = field(default_factory=dict)  # (row, channel) -> cell
    samples: list[Sample] = field(default_factory=list)

    def to_bytes(self) -> bytes:
        out = bytearray(self.name.encode("ascii").ljust(20, b"\0"))
        samples = self.samples + [Sample(volume=0)] * (31 - len(self.samples))
        for s in samples:
            out += s.name.encode("ascii").ljust(22, b"\0")
            out += struct.pack(">HBBHH", len(s.data) // 2, s.finetune, s.volume, s.loop_start // 2, s.loop_length // 2)
        out += bytes([len(self.order), 127]) + bytes(self.order).ljust(128, b"\0") + b"M.K."
        for number in range(max(self.order) + 1):
            cells = self.patterns.get(number, {})
            for row in range(64):
                for channel in range(4):
                    period, sample, command, param = cells.get((row, channel), (0, 0, 0, 0))
                    out += bytes([(sample & 0xF0) | period >> 8, period & 0xFF, (sample & 15) << 4 | command, param])
        for s in samples:
            out += s.data
        return bytes(out)


def square_wave_module() -> Module:
    """C-3 square wave, 32 bytes per cycle, looped: 3546895/214/32 = ~518 Hz."""
    wave = (b"\x40" * 16 + b"\xc0" * 16) * 4
    return Module(patterns={0: {(0, 0): (PERIODS[24], 1, 0, 0)}},
                  samples=[Sample("square", wave, loop_start=0, loop_length=len(wave))])
