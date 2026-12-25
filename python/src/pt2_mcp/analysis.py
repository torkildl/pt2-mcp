"""Musical and technical analysis. Pure functions on data that was read from the tracker, or on a WAV file.

A pattern is a list of 256 cells (64 rows of 4 channels), each [period, sample, command, parameter].
"""

from __future__ import annotations

import array
import math
import operator
import sys
import wave
from collections import Counter
from dataclasses import dataclass

from pt2_mcp.notation import CHANNELS, NAMES, PERIODS, ROWS, note_name
from pt2_mcp.synth import PAL_CLOCK

sumprod = getattr(math, "sumprod", None) or (lambda a, b: sum(map(operator.mul, a, b)))  # math.sumprod is new in 3.12

C2_RATE = PAL_CLOCK / 428
PITCH_CLASSES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
# Krumhansl and Kessler's key profiles
MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
MAX_ROWS = 100_000
MAX_AUDIO_SECONDS = 900


# --- the way through the song ---


@dataclass
class Step:
    """One row, including the time it is held by a pattern delay (EEx)."""

    position: int
    pattern: int
    row: int
    start: float  # seconds
    seconds: float
    speed: int
    ticks: int


def walk(order: list[int], patterns: dict[int, list]) -> tuple[list[Step], str]:
    """The rows in the order in which they play once, with times, and how the song ends: "loops", "stops" (F00) or
    "too_long". Keeps the same state as tickReplayer() in src/pt2_replayer.c, in CIA timing, because its quirks decide what
    is heard: a row that breaks and delays at once skips the row it breaks to, for instance."""
    steps: list[Step] = []
    speed, tempo, clock = 6, 125, 0.0
    loop_start, loop_count = [0] * CHANNELS, [0] * CHANNELS
    visited: set[tuple[int, int]] = set()
    position = row = break_row = 0
    delay = new_delay = 0  # pattDelTime2, pattDelTime
    wrapped = False
    effects = [(0, 0)] * CHANNELS
    while len(steps) < MAX_ROWS:
        reading = delay == 0  # otherwise the previous row is held
        old_tempo, stop, jump, back = tempo, False, False, False
        here = position
        if reading:
            visited.add((position, row))
            cells = patterns.get(order[position])
            effects = [tuple(cells[row * CHANNELS + c][2:]) if cells else (0, 0) for c in range(CHANNELS)]
        for channel, (command, param) in enumerate(effects):
            high, low = param >> 4, param & 15
            if command == 0xE and high == 6:  # also while the row is held
                if low == 0:
                    loop_start[channel] = row
                    continue
                loop_count[channel] = low if loop_count[channel] == 0 else loop_count[channel] - 1
                if loop_count[channel]:
                    break_row, back = loop_start[channel], True
                    visited -= {(position, r) for r in range(break_row, row + 1)}
            elif not reading:
                continue
            elif command == 0xF:
                if param == 0:
                    stop = True
                elif param < 32:
                    speed = param
                else:
                    tempo = param
            elif command == 0xB:
                position, break_row, jump = param - 1, 0, True
            elif command == 0xD:
                break_row, jump = high * 10 + low if high * 10 + low < ROWS else 0, True
            elif command == 0xE and high == 0xE:
                new_delay = low + 1
        seconds = 2.5 / old_tempo + (speed - 1) * 2.5 / tempo  # a new tempo works from the second tick
        if reading:
            steps.append(Step(here, order[here], row, clock, seconds, speed, speed))
        else:
            steps[-1].seconds += seconds
            steps[-1].ticks += speed
        clock += seconds
        if stop:
            return steps, "stops"
        row += 1
        if new_delay:
            delay, new_delay = new_delay, 0
        if delay:
            delay -= 1
            if delay:
                row -= 1
        if back:
            row, break_row = break_row, 0
        if row >= ROWS or jump:
            row, break_row = break_row, 0
            position = (position + 1) & 127
            if position >= len(order):
                position, wrapped = 0, True
        if not delay and (wrapped or (position, row) in visited):
            return steps, "loops"
    return steps, "too_long"


# --- pitch ---


def sample_pitch(data: list[int], loop: tuple[int, int] | None = None) -> float | None:
    """Cycles per sample value, if the sound has one clear, steady pitch (YIN method); otherwise None."""
    if loop:
        part = data[loop[0]:loop[0] + loop[1]]
        if len(part) < 2 or len(set(part)) < 2:
            return None
        data = part * -(-2048 // len(part))
    if len(data) < 256:
        return None
    window = min(1024, len(data) // 4)
    peak = max(range(len(data)), key=lambda i: abs(data[i]))
    first = min(peak, len(data) - 4 * window)
    found = [yin(data[start:start + 2 * window]) for start in (first, first + 2 * window)]
    if None in found or abs(math.log2(found[0] / found[1])) > 0.04:  # half a semitone: a gliding or changing sound
        return None
    return found[0]


def yin(x: list[int]) -> float | None:
    window = len(x) // 2
    mean = sum(x) / len(x)
    x = [v - mean for v in x]
    if max(map(abs, x)) < 2:
        return None
    head = x[:window]
    energy = sumprod(head, head)
    first, total = energy, 0.0
    curve = [1.0]
    for lag in range(1, window):
        energy += x[lag + window - 1] ** 2 - x[lag - 1] ** 2
        difference = max(0.0, first + energy - 2 * sumprod(head, x[lag:lag + window]))
        total += difference
        curve.append(difference * lag / total if total else 1.0)
    for lag in range(2, window - 1):
        if curve[lag] < 0.15 and curve[lag] <= curve[lag + 1]:
            left, middle, right = curve[lag - 1:lag + 2]
            bend = left - 2 * middle + right
            period = lag + (0.5 * (left - right) / bend if bend > 0 else 0)
            return 1 / refine(curve, period)
    return None


def refine(curve: list[float], period: float) -> float:
    """A period of few values is known more exactly from the distance of many periods."""
    times = 1
    while 2 * times * period + 2 < len(curve):
        times *= 2
        near = round(times * period)
        lag = min(range(max(1, near - 1), near + 2), key=curve.__getitem__)
        if curve[lag] > 0.5:
            break
        left, middle, right = curve[lag - 1:lag + 2]
        bend = left - 2 * middle + right
        period = (lag + (max(-1.0, min(1.0, 0.5 * (left - right) / bend)) if bend > 0 else 0)) / times
    return period


def describe_pitch(frequency: float) -> str:
    """518.0 -> "C5 -17 cents" (scientific pitch: A4 is 440 Hz)."""
    midi = 69 + 12 * math.log2(frequency / 440)
    nearest = round(midi)
    return f"{PITCH_CLASSES[nearest % 12]}{nearest // 12 - 1} {round((midi - nearest) * 100):+d} cents"


def estimate_key(weights: list[float]) -> dict:
    """Best matching keys for 12 pitch class weights. Always an estimate: "confidence" says how clear it is."""
    if sum(weights) <= 0 or max(weights) == min(weights):
        return {"key": None, "confidence": "none"}
    scores = []
    for profile, mode in ((MAJOR, "major"), (MINOR, "minor")):
        for tonic in range(12):
            scores.append((correlation(weights, [profile[(i - tonic) % 12] for i in range(12)]), f"{PITCH_CLASSES[tonic]} {mode}"))
    scores.sort(reverse=True)
    distinct = sum(w > 0.02 * sum(weights) for w in weights)
    margin = scores[0][0] - scores[1][0]
    confidence = "low" if distinct < 5 or scores[0][0] < 0.7 or margin < 0.04 else "medium" if margin < 0.12 else "high"
    return {"key": scores[0][1], "confidence": confidence, "correlation": round(scores[0][0], 2),
            "alternatives": [{"key": name, "correlation": round(score, 2)} for score, name in scores[1:4]]}


def correlation(a: list[float], b: list[float]) -> float:
    mean_a, mean_b = sum(a) / len(a), sum(b) / len(b)
    a, b = [v - mean_a for v in a], [v - mean_b for v in b]
    size = math.sqrt(sumprod(a, a) * sumprod(b, b))
    return sumprod(a, b) / size if size else 0.0


# --- patterns and songs ---


def note_range(periods: list[int]) -> list[str] | None:
    return [note_name(max(periods)), note_name(min(periods))] if periods else None


def percentages(counts: dict) -> dict[str, int]:
    total = sum(counts.values())
    return {str(key): round(100 * value / total) for key, value in sorted(counts.items(), key=lambda item: -item[1])} if total else {}


def effect_name(command: int, param: int) -> str:
    return f"E{param >> 4:X}x" if command == 14 else f"{command:X}xx"


def pattern_report(cells: list[list[int]]) -> dict:
    """What is written in one pattern."""
    notes, samples, effects = Counter(), Counter(), Counter()
    channels, onsets = [], set()
    for channel in range(CHANNELS):
        column = cells[channel::CHANNELS]
        periods = [cell[0] for cell in column if cell[0]]
        rows = [row for row, cell in enumerate(column) if cell[0]]
        onsets.update(rows)
        for period, sample, command, param in column:
            if period in PERIODS:
                notes[NAMES[PERIODS.index(period) % 12].rstrip("-")] += 1
            if sample:
                samples[sample] += 1
            if command or param:
                effects[effect_name(command, param)] += 1
        channels.append({"channel": channel + 1, "notes": len(periods), "range": note_range(periods),
                         "rhythm": "".join("x" if cell[0] else "." for cell in column),
                         "samples": sorted({cell[1] for cell in column if cell[1]})})
    rows = [cells[r * CHANNELS:(r + 1) * CHANNELS] for r in range(ROWS)]
    repeats = next((n for n in (1, 2, 4, 8, 16, 32) if all(rows[r] == rows[r - n] for r in range(n, ROWS))), None)
    grid = math.gcd(*onsets) if onsets else 0
    return {"empty": not any(map(any, cells)), "notes": sum(notes.values()), "note_names_percent": percentages(notes),
            "samples": {str(k): v for k, v in sorted(samples.items())}, "effects": dict(effects.most_common()), "channels": channels,
            "rows_with_notes": len(onsets), "note_grid_rows": grid or None, "repeats_every_rows": repeats}


@dataclass
class Instrument:
    """What the analysis needs to know about a sample."""

    length: int
    volume: int
    looped: bool
    pitch: float | None  # cycles per byte
    finetune: int = 0


def silent_notes(steps: list[Step], patterns: dict[int, list], instruments: dict[int, Instrument]) -> list[tuple[int, int, int, str]]:
    """(pattern, row, channel, reason) for notes that never start, the first time each is played."""
    found: dict[tuple[int, int, int], str] = {}
    activity(steps, patterns, instruments, found)
    return [(*place, reason) for place, reason in found.items()]


def activity(steps: list[Step], patterns: dict[int, list], instruments: dict[int, Instrument],
             silent: dict[tuple[int, int, int], str] | None = None) -> tuple[list[dict], list[float], bool]:
    """Per channel: how much of the time it sounds and with what. Also pitch class weights in seconds, and whether they come
    from samples with a recognised pitch (otherwise from the note names). Tremolo and slides of pitch are not followed."""
    total = steps[-1].start + steps[-1].seconds if steps else 0.0
    tuned, named = [0.0] * 12, [0.0] * 12
    channels = []
    for channel in range(CHANNELS):
        sounding, by_sample, count, periods, commands = 0.0, Counter(), 0, [], Counter()
        chosen = playing = period = volume = 0  # chosen: for the next note
        left = 0.0  # seconds until the sound ends by itself
        for step in steps:
            new, number, command, param = patterns[step.pattern][step.row * CHANNELS + channel] if step.pattern in patterns else (0, 0, 0, 0)
            high, low = param >> 4, param & 15
            if command or param:
                commands[effect_name(command, param)] += 1
            if number:
                chosen = number
                volume = instruments[number].volume if number in instruments else 0
                if left == math.inf:  # the sounding loop is replaced by that of the new sample
                    playing, tool = number, instruments.get(number)
                    left = math.inf if tool and tool.looped else 0.0
            begin, end = 0.0, step.seconds  # the part of the row in which this cell's sound is heard
            if new:
                count += 1
                periods.append(new)
                if command in (3, 5):
                    if left > 0:
                        period = new
                    elif silent is not None:
                        silent.setdefault((step.pattern, step.row, channel + 1),
                                          f"{command:X}xx only slides a note that is already sounding, so this one is not heard")
                elif command == 14 and high == 13 and low >= step.speed:
                    if silent is not None:
                        silent.setdefault((step.pattern, step.row, channel + 1),
                                          f"ED{low:X} waits longer than the row lasts (speed {step.speed}), so the note is not heard")
                else:
                    if command == 14 and high == 13:
                        begin = step.seconds * low / step.ticks
                        if left > 0 and volume > 0:  # the old sound goes on until then
                            sounding += min(left, begin)
                            by_sample[playing] += min(left, begin)
                    period, playing, tool = new, chosen, instruments.get(chosen)
                    left = 0.0
                    if tool and tool.length:
                        skipped = param * 256 if command == 9 else 0
                        left = math.inf if tool.looped else max(0, tool.length - skipped) * period / PAL_CLOCK / 2 ** (tool.finetune / 96)
            before = volume
            if command == 0xC:
                before = volume = min(param, 64)
            elif command in (5, 6, 10):
                slides = step.ticks - 1
                volume = min(64, volume + high * slides) if high else max(0, volume - low * slides)
            elif command == 14 and high == 10:
                before = volume = min(64, volume + low)
            elif command == 14 and high == 11:
                before = volume = max(0, volume - low)
            elif command == 14 and high == 12 and low < step.speed:
                end, volume = step.seconds * low / step.ticks, 0
            elif command == 14 and high == 9 and low and period and 0 < left < step.seconds:
                left = step.seconds  # struck again and again
            if left > 0:
                span = max(0.0, min(left, end - begin))
                left -= step.seconds - begin
                if max(before, volume) > 0 and span > 0 and period:
                    sounding += span
                    by_sample[playing] += span
                    steps_up = [0, high, low] if command == 0 and param else [0]
                    tool = instruments.get(playing)
                    for up in steps_up:
                        weight = span * (before + volume) / 128 / len(steps_up)
                        named[round(12 * math.log2(856 / period) + up) % 12] += weight
                        if tool and tool.pitch:
                            hertz = tool.pitch * PAL_CLOCK / period * 2 ** (tool.finetune / 96)
                            tuned[round(69 + 12 * math.log2(hertz / 440) + up) % 12] += weight
        channels.append({"channel": channel + 1, "notes": count, "sounding_percent": round(100 * sounding / total) if total else 0,
                         "range": note_range(periods), "samples_percent": percentages(by_sample), "effects": dict(commands.most_common(8))})
    known = sum(tuned) > 0
    return channels, tuned if known else named, known


def similar_patterns(patterns: dict[int, list]) -> tuple[list[list[int]], list[dict]]:
    """Groups of identical patterns, and pairs that share at least three quarters of their non-empty cells."""
    groups: dict[tuple, list[int]] = {}
    for number, cells in sorted(patterns.items()):
        groups.setdefault(tuple(map(tuple, cells)), []).append(number)
    distinct = [(numbers[0], cells) for cells, numbers in groups.items()]
    pairs = []
    for i, (first, a) in enumerate(distinct):
        for second, b in distinct[i + 1:]:
            used = sum(any(x) or any(y) for x, y in zip(a, b, strict=True))
            same = sum(x == y and any(x) for x, y in zip(a, b, strict=True))
            if used and same / used >= 0.75:
                pairs.append({"patterns": [first, second], "same_percent": round(100 * same / used)})
    pairs.sort(key=lambda pair: -pair["same_percent"])
    return [numbers for numbers in groups.values() if len(numbers) > 1], pairs[:20]


def song_report(order: list[int], patterns: dict[int, list], instruments: dict[int, Instrument]) -> dict:
    steps, ending = walk(order, patterns)
    channels, weights, tuned = activity(steps, patterns, instruments)
    identical, similar = similar_patterns(patterns)
    played = {step.pattern for step in steps}
    effects = Counter(effect_name(c[2], c[3]) for n in patterns for c in patterns[n] if c[2] or c[3])
    used = {c[1] for n in played & set(patterns) for c in patterns[n] if c[1]}
    key = estimate_key(weights)
    if not tuned and key["key"]:
        key = {**key, "confidence": "low", "note": "No sample has a recognisable pitch, so this only follows the note names"}
    return {
        "seconds": round(steps[-1].start + steps[-1].seconds, 1), "ending": ending,
        "tonality": key, "pitch_classes_percent": percentages({PITCH_CLASSES[i]: w for i, w in enumerate(weights) if w}),
        "channels": channels, "identical_patterns": identical, "similar_patterns": similar,
        "patterns_never_played": sorted(set(patterns) - played),
        "positions_never_played": sorted(set(range(len(order))) - {step.position for step in steps}),
        "samples_never_played": sorted(set(instruments) - used), "effects": dict(effects.most_common()),
    }


# --- sound ---


def decibel(value: float) -> float | None:
    """Relative to full scale (1.0). None is silence."""
    return round(20 * math.log10(value), 1) if value > 0 else None


def sample_report(raw: bytes, loop: tuple[int, int] | None, finetune: int = 0) -> dict:
    """Times and pitch are those heard at C-2, with the finetune."""
    data = array.array("b", raw).tolist()
    if not data:
        return {"empty": True}
    peak = max(max(data), -min(data)) / 128
    frequency = sample_pitch(data, loop)
    rate = C2_RATE * 2 ** (finetune / 96)
    report = {
        "seconds_at_C-2": round(len(data) / rate, 3), "looped": loop is not None, "peak_db": decibel(peak),
        "rms_db": decibel(math.sqrt(sumprod(data, data) / len(data)) / 128),
        "samples_at_limit": data.count(127) + data.count(-128), "dc_offset_percent": round(100 * sum(data) / len(data) / 128, 1),
        "pitch": None,
    }
    if loop:
        report["loop_seconds_at_C-2"] = round(loop[1] / rate, 4)
        end = loop[0] + loop[1]
        report["loop_step_percent"] = round(100 * abs(data[end - 1] - data[loop[0]]) / 256)
    if frequency:
        at_c2 = frequency * rate
        report["pitch"] = {"hz_at_C-2": round(at_c2, 1), "note_at_C-2": describe_pitch(at_c2)}
    return report


def wav_report(path: str) -> dict:
    """Levels, clipping, silence and the course of the loudness of a PCM WAV file."""
    try:
        with wave.open(path, "rb") as file:
            channels, width, rate, frames = file.getnchannels(), file.getsampwidth(), file.getframerate(), file.getnframes()
            if width != 2 or channels not in (1, 2) or not rate:
                raise ValueError("only 16-bit mono or stereo WAV files can be analysed, such as those from render_wav")
            wanted = min(frames, MAX_AUDIO_SECONDS * rate)
            size = max(rate // 10, -(-wanted // 32))
            low, high = [0] * channels, [0] * channels
            total, squares, limit = [0] * channels, [0] * channels, [0] * channels
            cross, curve, done = 0, [], 0
            first = last = None
            while done < wanted:
                block = array.array("h", file.readframes(min(size, wanted - done)))
                if sys.byteorder == "big":
                    block.byteswap()
                count = len(block) // channels
                if not count:
                    break
                energy, sides = 0, []
                for c in range(channels):
                    side = block[c::channels].tolist()
                    sides.append(side)
                    top, bottom, power = max(side), min(side), sumprod(side, side)
                    high[c], low[c] = max(high[c], top), min(low[c], bottom)
                    total[c] += sum(side)
                    squares[c] += power
                    energy += power
                    if top == 32767 or bottom == -32768:
                        limit[c] += side.count(32767) + side.count(-32768)
                    if max(top, -bottom) > 32:  # about -60 dB
                        starts = done + next(i for i, v in enumerate(side) if abs(v) > 32)
                        ends = done + count - next(i for i, v in enumerate(reversed(side)) if abs(v) > 32)
                        first = starts if first is None else min(first, starts)
                        last = ends if last is None else max(last, ends)
                if channels == 2:
                    cross += sumprod(*sides)
                curve.append(decibel(math.sqrt(energy / (count * channels)) / 32768))
                done += count
    except (wave.Error, EOFError) as error:
        raise ValueError(f"not a readable PCM WAV file: {error}") from None
    if not done:
        raise ValueError("the file contains no sound data")
    report = {
        "seconds": round(frames / rate, 2), "analysed_seconds": round(done / rate, 2), "sample_rate": rate, "channels": channels,
        "peak_db": decibel(max(*high, *(-v for v in low)) / 32768), "rms_db": decibel(math.sqrt(sum(squares) / (done * channels)) / 32768),
        "clipped_values": sum(limit), "dc_offset_percent": round(100 * max(map(abs, total)) / done / 32768, 2),
        "silent": first is None, "silence_at_start_seconds": round((done if first is None else first) / rate, 2),
        "silence_at_end_seconds": round((done - (last or 0)) / rate, 2),
        "loudness_curve_db": curve, "curve_step_seconds": round(size / rate, 2),
    }
    if channels == 2:
        report["rms_db_left_right"] = [decibel(math.sqrt(v / done) / 32768) for v in squares]
        report["stereo_correlation"] = round(cross / math.sqrt(squares[0] * squares[1]), 2) if all(squares) else None
    return report
