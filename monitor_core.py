"""GUI-independent parsing and virtual-bulb state logic."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Optional


SCORE_PATTERN = re.compile(
    r"\bScore\s*=\s*"
    r"(?P<score>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)",
    re.IGNORECASE,
)
VID_PATTERN = re.compile(r"\bVID\s*=\s*(?P<vid>0x[0-9a-f]+|[0-9a-f]+)", re.IGNORECASE)


def parse_source_score(line: str) -> Optional[tuple[str, float]]:
    """Extract a source VID and finite score; use a legacy key without a VID."""
    score = parse_score(line)
    if score is None:
        return None
    match = VID_PATTERN.search(line)
    source = match.group("vid").upper() if match else "Score"
    return source, score


def parse_score(line: str) -> Optional[float]:
    """Extract a finite Score value from one serial line."""
    match = SCORE_PATTERN.search(line)
    if match is None:
        return None
    value = float(match.group("score"))
    return value if math.isfinite(value) else None


@dataclass
class BulbController:
    """Implement strict threshold activation and continuous delayed-off."""

    threshold: float = 0.5
    off_delay: float = 5.0
    is_on: bool = False
    below_since: Optional[float] = None
    last_score: Optional[float] = None

    def __post_init__(self) -> None:
        self._validate(self.threshold, self.off_delay)

    @staticmethod
    def _validate(threshold: float, off_delay: float) -> None:
        if not math.isfinite(threshold):
            raise ValueError("Threshold must be a finite number.")
        if not math.isfinite(off_delay) or off_delay < 0:
            raise ValueError("Off delay must be a finite number at least 0.")

    def configure(self, threshold: float, off_delay: float, now: float) -> None:
        """Apply settings and re-evaluate the most recent score."""
        self._validate(threshold, off_delay)
        self.threshold = threshold
        self.off_delay = off_delay
        if self.last_score is None:
            return
        if self.last_score > self.threshold:
            self.is_on = True
            self.below_since = None
        elif self.is_on and self.below_since is None:
            self.below_since = now
        self.tick(now)

    def observe(self, score: float, now: float) -> bool:
        """Consume a score and return True if the bulb state changed."""
        old_state = self.is_on
        self.last_score = score
        if score > self.threshold:
            self.is_on = True
            self.below_since = None
        elif self.is_on:
            if self.below_since is None:
                self.below_since = now
            self.tick(now)
        else:
            self.below_since = None
        return self.is_on != old_state

    def tick(self, now: float) -> bool:
        """Advance the off timer even when no new serial data arrives."""
        old_state = self.is_on
        if (
            self.is_on
            and self.below_since is not None
            and now - self.below_since >= self.off_delay
        ):
            self.is_on = False
            self.below_since = None
        return self.is_on != old_state

    def off_countdown(self, now: float) -> Optional[float]:
        if not self.is_on or self.below_since is None:
            return None
        return max(0.0, self.off_delay - (now - self.below_since))
