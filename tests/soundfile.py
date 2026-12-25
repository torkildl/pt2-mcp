"""Writers for the sample formats that can be imported, independent of the tracker."""
import math
import struct


def chunk(name: bytes, body: bytes, order: str = "<") -> bytes:
    return name + struct.pack(order + "I", len(body)) + body + b"\0" * (len(body) & 1)


def wav(frames: bytes, rate: int = 16574, channels: int = 1, bits: int = 8, fmt: int = 1, loop: tuple[int, int] | None = None) -> bytes:
    size = channels * bits // 8
    body = chunk(b"fmt ", struct.pack("<HHIIHH", fmt, channels, rate, rate * size, size, bits)) + chunk(b"data", frames)
    if loop:
        body += chunk(b"smpl", struct.pack("<9I6I", 0, 0, 0, 60, 0, 0, 0, 1, 0, 0, 0, loop[0], loop[1] - 1, 0, 0))
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WAVE" + body


def aiff(frames: bytes, rate: int = 16574, channels: int = 1, bits: int = 8) -> bytes:
    exponent = rate.bit_length() - 1
    extended = struct.pack(">HQ", exponent + 16383, rate << (63 - exponent))
    count = len(frames) // (channels * bits // 8)
    body = chunk(b"COMM", struct.pack(">HIH", channels, count, bits) + extended, ">")
    body += chunk(b"SSND", struct.pack(">II", 0, 0) + frames, ">")
    return b"FORM" + struct.pack(">I", len(body) + 4) + b"AIFF" + body


def iff(frames: bytes, rate: int = 16574, loop: tuple[int, int] | None = None) -> bytes:
    start, length = loop or (len(frames), 0)
    body = chunk(b"VHDR", struct.pack(">IIIHBBI", start, length, 0, rate, 1, 0, 0x10000), ">") + chunk(b"BODY", frames, ">")
    return b"FORM" + struct.pack(">I", len(body) + 4) + b"8SVX" + body


def sine(frames: int, cycle: float, peak: float = 1.0) -> list[float]:
    return [peak * math.sin(2 * math.pi * i / cycle) for i in range(frames)]


def signed8(values: list[float]) -> bytes:
    return bytes(round(v * 127) & 0xFF for v in values)
