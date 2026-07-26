"""How much to trust a number, expressed in the number itself.

A dashboard that renders "you finish 38% of the games you start" identically
whether it rests on 130 games or 3 is lying by omission. Every metric in this
package returns a `Stat`, and the UI is expected to visibly de-emphasise
anything below `MEDIUM` and refuse to headline anything at `NONE`.

The thresholds are deliberately blunt. There's no pretence of a confidence
interval here — most of these quantities aren't sampled from anything
stationary, so an interval would be more misleading than a label.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Optional

HIGH, MEDIUM, LOW, NONE = "high", "medium", "low", "none"

#: Observation counts at which a metric starts being worth reading.
THRESHOLDS = {HIGH: 30, MEDIUM: 10, LOW: 3}


def level_for(n: int) -> str:
    if n >= THRESHOLDS[HIGH]:
        return HIGH
    if n >= THRESHOLDS[MEDIUM]:
        return MEDIUM
    if n >= THRESHOLDS[LOW]:
        return LOW
    return NONE


@dataclass
class Stat:
    """A number that knows how well supported it is."""
    value: Optional[float] = None
    n: int = 0
    unit: str = ""
    label: str = ""
    #: Why this might be wrong. Rendered next to the value, not hidden away.
    caveat: str = ""
    confidence: str = field(default="")
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.confidence:
            self.confidence = level_for(self.n) if self.value is not None else NONE

    @property
    def usable(self) -> bool:
        return self.value is not None and self.confidence != NONE

    def to_dict(self) -> dict:
        return asdict(self)


def stat(value: Optional[float], n: int, unit: str = "", label: str = "",
         caveat: str = "", confidence: Optional[str] = None) -> Stat:
    return Stat(value=value, n=n, unit=unit, label=label, caveat=caveat,
                confidence=confidence or "")
