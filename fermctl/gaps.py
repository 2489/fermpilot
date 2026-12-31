"""Where readings are missing, and why (FC-210: a gap is shown as a gap, never filled in)."""

import json
from dataclasses import dataclass

LONGER = 1.75                            # times the interval: from here on a reading is missing
LINK = {"down": "the ITC did not answer", "refused": "the ITC refused the key (914): power-cycle it",
        "unit": "the ITC was set to °F", "bad": "answers not understood"}


@dataclass(frozen=True)
class Gap:
    t0: int                              # last reading before it
    t1: int                              # first reading after it, or the end of what was asked
    why: tuple[str, ...]                 # empty: not explained
    open: bool = False                   # no reading since

    @property
    def seconds(self) -> int:
        return self.t1 - self.t0


def _why(event) -> str | None:
    d = json.loads(event["detail"])
    return {"start": lambda: d["before"],
            "late": lambda: f"the program was held up for {d['by_s']} s",
            "clock_step": lambda: f"the clock was moved by {d['moved_s']} s",
            "repaired": lambda: "damaged database, went on from " + (d["went_on_from"] or "an empty one"),
            }.get(event["kind"], lambda: None)()


def gaps(store, device_id: int, t0: int, t1: int) -> list[Gap]:
    found, last, every, links = [], None, None, {}
    events = store.all("SELECT t, kind, detail FROM event WHERE t BETWEEN ? AND ?"
                       " AND (device_id IS NULL OR device_id = ?) ORDER BY t, id", t0 - 60, t1 + 60, device_id)

    def close(at, still_open=False):
        why = [LINK[k] for k in links]
        for e in events:
            if last < e["t"] <= at + 1 and (text := _why(e)) and text not in why:
                why.append(text)
        found.append(Gap(last, at, tuple(why), still_open))

    for t, step, link in store.db.execute("SELECT t, every_s, link FROM sample WHERE device_id = ? AND t BETWEEN ? AND ?"
                                          " ORDER BY t, id", (device_id, t0, t1)):
        if last is None:
            last, every = t, step        # also when it is a failure: the gap then begins with the first sample
            if link != "ok":
                links[link] = True
            continue
        if link != "ok":
            links[link] = True
            continue
        if links or t - last > LONGER * every:
            close(t)
        last, every, links = t, step, {}
    if last is not None and (links or t1 - last > LONGER * every):
        close(t1, True)
    return found
