"""Deterministic generation of simple samples (signed 8-bit), so that music can be made without any sample files."""

from __future__ import annotations

import math
import random

PAL_CLOCK = 3546895.0
MAX_LENGTH = 65534
CYCLES = ("sine", "triangle", "sawtooth", "square", "pulse")
NOISES = ("noise", "kick", "snare", "hihat")


def to_bytes(values: list[float]) -> bytes:
    """Scale to full 8-bit range, and pad to an even length."""
    peak = max((abs(v) for v in values), default=0.0) or 1.0
    data = bytes(round(v / peak * 127) & 0xFF for v in values)
    return data + b"\0" * (len(data) & 1)


def cycle(shape: str, length: int) -> list[float]:
    phases = [(i + 0.5) / length for i in range(length)]
    if shape == "sine":
        return [math.sin(2 * math.pi * p) for p in phases]
    if shape == "triangle":
        return [1 - 4 * abs(p - 0.5) for p in phases]
    if shape == "sawtooth":
        return [2 * p - 1 for p in phases]
    return [1.0 if p < (0.5 if shape == "square" else 0.25) else -1.0 for p in phases]


def looped_wave(shape: str, cycle_length: int = 32) -> bytes:
    """One cycle, to be looped. With 32 bytes, C-3 sounds as the C at 518 Hz (one octave above middle C)."""
    if shape not in CYCLES:
        raise ValueError(f"unknown waveform {shape!r}")
    return to_bytes(cycle(shape, cycle_length))


def percussion(kind: str, seconds: float = 0.25, rate: float = PAL_CLOCK / 428, seed: int = 1) -> bytes:
    """An unlooped sound that has its natural speed when played at C-2."""
    length = min(MAX_LENGTH, max(2, round(seconds * rate)))
    rng = random.Random(seed)
    values, phase, previous = [], 0.0, 0.0
    for i in range(length):
        t = i / rate
        decay = math.exp(-5 * i / length)
        white = rng.uniform(-1, 1)
        if kind == "noise":
            values.append(white)
        elif kind == "kick":
            phase += (45 + 160 * math.exp(-30 * t)) / rate
            values.append(math.sin(2 * math.pi * phase) * decay)
        elif kind == "snare":
            phase += 180 / rate
            values.append((0.7 * white + 0.5 * math.sin(2 * math.pi * phase) * decay) * decay)
        elif kind == "hihat":
            values.append((white - previous) * math.exp(-8 * i / length))  # crude high-pass
            previous = white
        else:
            raise ValueError(f"unknown sound {kind!r}")
    if kind != "noise":  # avoid a click at the end
        fade = min(64, length)
        for i in range(fade):
            values[length - 1 - i] *= i / fade
    return to_bytes(values)
