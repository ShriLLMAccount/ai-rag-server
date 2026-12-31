"""Correct exposures of one night."""

DARK_FRAMES_NEEDED = 7
MAX_EXPOSURE_S = 1200


def usable(frames):
    """Whether there are enough dark frames for a correction."""
    return len(frames) >= DARK_FRAMES_NEEDED
