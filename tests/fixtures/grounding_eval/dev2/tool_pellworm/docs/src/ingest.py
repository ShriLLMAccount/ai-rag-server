"""Receive radio frames from the stick and turn them into readings.

Frame layout, little endian, 22 bytes in total:

    offset  size  field
    0       1     sync byte, always 0xB7
    1       1     slot number of the scale, 1 to 24
    2       4     unix time, taken from the clock of the scale
    6       4     weight in grams, signed
    10      2     temperature in tenths of a degree, signed
    12      1     battery in percent
    13      1     flags, bit 0: a tare is running
    14      6     reserved
    20      2     checksum (CRC-16) over bytes 0 to 19
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from statistics import median

FRAME_LEN = 22
SYNC = 0xB7
MAX_CLOCK_SKEW_S = 75
DUPLICATE_WINDOW_S = 30
MEDIAN_SAMPLES = 5


class FrameError(ValueError):
    """The bytes are not a valid frame."""


@dataclass(frozen=True)
class Reading:
    slot: int
    time: int
    weight_g: int
    temperature_c: float
    battery_percent: int
    taring: bool


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def decode_frame(raw: bytes) -> Reading:
    """Decode one frame. Raises FrameError; the caller counts the error and goes on."""
    if len(raw) != FRAME_LEN:
        raise FrameError(f"expected {FRAME_LEN} bytes, got {len(raw)}")
    sync, slot, time, weight, temp, battery, flags, _, crc = struct.unpack("<BBIihBB6sH", raw)
    if sync != SYNC:
        raise FrameError("wrong sync byte")
    if crc != crc16(raw[:20]):
        raise FrameError("checksum mismatch")
    return Reading(slot, time, weight, temp / 10, battery, bool(flags & 1))


def correct_time(reading_time: int, received_at: int) -> int:
    """Trust the scale unless its clock is off by more than MAX_CLOCK_SKEW_S."""
    if abs(received_at - reading_time) > MAX_CLOCK_SKEW_S:
        return received_at
    return reading_time


def is_duplicate(new: Reading, last: Reading | None) -> bool:
    """A scale repeats a frame if it hears no answer; the copy must not be stored twice."""
    if last is None or new.slot != last.slot:
        return False
    return new.weight_g == last.weight_g and new.time - last.time < DUPLICATE_WINDOW_S


def smooth(weights: list[int]) -> float:
    """Median of the latest samples, so that a bird on the roof does not show up in the curve."""
    return median(weights[-MEDIAN_SAMPLES:])
