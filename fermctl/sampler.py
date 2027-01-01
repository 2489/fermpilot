"""One sample at a time: ask, ask again if need be, keep the answer or the lack of one (FC-204, 210)."""

import logging

from .driver import KeyRefused, LinkError

TRIES = 3
PAUSE_S = 2.0
NO_NEW_TRY_AFTER_S = 15.0                # so that a slow failure cannot run into the next sample

log = logging.getLogger("fermctl")


class Sampler:
    def __init__(self, itc, store, clock, times, device):
        self.itc, self.store, self.clock, self.times = itc, store, clock, times
        self.device = device
        self.last = None                 # the last answer
        self.reading = None              # the answer of this sample, None if there was none
        row = store.one("SELECT link FROM sample WHERE device_id = ? ORDER BY id DESC LIMIT 1", device["id"])
        self.link = row["link"] if row else "ok"
        self.alarms = store.alarms(device["id"])

    def tick(self, alive=lambda: None, stopping=lambda: False, wanted=lambda: (None, None)) -> str:
        """wanted: what the running programme wants now, kept with the sample."""
        self.reading = None
        reading, link, why, tries = self._read(alive, stopping)
        if link != "ok" and stopping():
            return link                  # told to stop in the middle of it: that says nothing about the ITC
        mono = self.clock.mono()
        self.store.add_sample(self.device, self.times.boot_id, mono, self.times.utc(mono), link, tries, reading, wanted())
        if link != self.link:
            self.times.event("link_back" if link == "ok" else "link_lost", self.device["id"],
                             **({} if link == "ok" else {"link": link, "why": why}))
            log.warning("link: %s", "back" if link == "ok" else f"{link}: {why}")
        if reading and reading.alarm_low is not None and (reading.alarm_low, reading.alarm_high) != self.alarms:
            self.alarms = reading.alarm_low, reading.alarm_high
            self.times.event("alarms", self.device["id"], low=reading.alarm_low, high=reading.alarm_high)
        self.link = link
        self.last = reading or self.last
        self.reading = reading
        return link

    def _read(self, alive, stopping):
        start, link, why, n = self.clock.mono(), "down", "", 0
        while n < TRIES:
            if n:
                if stopping() or self.clock.mono() - start > NO_NEW_TRY_AFTER_S:
                    break
                self.clock.sleep(PAUSE_S)
            n += 1
            alive()
            try:
                return self.itc.read(), "ok", "", n
            except LinkError as err:
                why = str(err)
                link = {"unit": "unit", "incomplete": "bad"}.get(err.code, "down")
                if isinstance(err, KeyRefused):
                    link = "refused"
            except Exception as err:     # whatever a garbled answer does to the library must not stop the logging
                link, why = "bad", f"{type(err).__name__}: {err}"
            self.itc.close()             # the next try, or the next sample, opens a new connection
            if link == "unit" or link == "refused" and n == 2:
                break                    # asking on does not cure these; 914 can also be a lost negotiation, so once more
        return None, link, why, n
