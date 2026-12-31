"""Temp Limit High and Low (FC-233, FC9; design 3): which values the ITC should have, as a pure rule.

The set point is only ever moved to where the beer already is, in steps, and the differences do the
rest: the one on the idle side is wide, the one on the guarded side always points at the limit.
"""

from dataclasses import dataclass

from .itc import BAND_C, DIFF_C, SAME, Values


@dataclass(frozen=True)
class Limit:
    kind: str                    # "high": cool at the limit, never heat. "low": heat at it, never cool
    limit_c: float
    step_c: float = 1.0
    wide_c: float = 15.0
    narrow_c: float = 0.3                # of the guarded side
    band: tuple[float, float] = BAND_C

    def __post_init__(self):
        if self.kind not in ("high", "low"):
            raise ValueError(f"a limit is 'high' or 'low', not {self.kind!r}")
        if self.step_c < 0.1:
            raise ValueError("the step is at least 0.1 °C")

    def values(self, beer_c: float, set_c: float | None) -> Values:
        """The values for this moment. set_c is the set point inside this limit, None on entering it."""
        up = self.kind == "high"
        capped = min(beer_c, self.limit_c) if up else max(beer_c, self.limit_c)
        past = set_c is not None and (set_c > self.limit_c + SAME if up else set_c < self.limit_c - SAME)
        if past:                         # the settings can move a limit past the set point
            sp = max(self.band[0], min(self.band[1], capped))
        elif set_c is None:
            sp = capped
        else:
            due = min(set_c + self.step_c, self.limit_c) if up else max(set_c - self.step_c, self.limit_c)
            reached = beer_c >= due - 1e-9 if up else beer_c <= due + 1e-9
            sp = capped if reached else set_c
        stays = set_c is not None and not past and not self.band[0] <= round(sp, 1) <= self.band[1]
        if stays:                        # the settings do not allow that step: the set point waits where it is, the guard still points at the limit
            sp = set_c
        guard = abs(self.limit_c - sp) + self.narrow_c
        guard = round(min(max(guard, DIFF_C[0]), DIFF_C[1]), 1)
        sp = None if stays else round(sp, 1)
        return Values(sp, self.wide_c, guard) if up else Values(sp, guard, self.wide_c)

    def leave(self, beer_c: float) -> Values:
        """Back to full control: set point to the beer, then both differences narrow (FC-239)."""
        return Values(round(beer_c, 1), self.narrow_c, self.narrow_c)
