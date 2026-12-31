"""The link to the ITC, at the level of raw Tuya data points (DPs).

Two drivers have the same two methods: `TuyaDriver` here, and `SimDriver` in sim.py.
Everything above this level (itc.py) is the same code in a test and on the real unit.

    status() -> {104: 184, 106: 180, ...}   every DP the unit reports
    write({106: 185})                       send once, never again by itself

Both raise LinkError. After a failed write nobody knows whether it landed: read back, do not resend.
"""

import time
from typing import Protocol

KEY_OR_VERSION = "914"
NEEDED = {"104", "106"}                  # temperature and set point: in every whole answer
BURST_S = 8.0                            # calls closer together than this share a connection, whatever `persist` says


class LinkError(Exception):
    """No usable answer from the ITC."""

    def __init__(self, message: str, code: str = ""):
        super().__init__(message)
        self.code = code


class KeyRefused(LinkError):
    """The key or the protocol version is wrong, or the unit has stopped negotiating.

    The second case is reported for this very model after a day or so of polling
    (tinytuya issue 659): only a power cycle of the ITC cured it.
    """


class Driver(Protocol):
    def status(self) -> dict[int, object]: ...

    def write(self, dps: dict[int, object]) -> None: ...

    def close(self) -> None: ...


class TuyaDriver:
    """The real unit, through tinytuya, on TCP port 6668.

    persist=True keeps one connection open. False opens a new one after a pause, which on protocol 3.4
    means a new key negotiation. The author's ITC hangs up when nothing is asked for less than a minute
    (T2, 2026-12-29), so between samples it must be a new one; but it also stopped negotiating (914) after
    some hundred new ones within minutes (T5, the same day), so a write and its reading back share one.
    """

    def __init__(self, device_id: str, address: str, local_key: str, version: float = 3.4,
                 persist: bool = True, timeout: float = 5.0, port: int = 6668):
        import tinytuya  # here, so that the simulator needs nothing installed

        if not (device_id and address and local_key):
            raise ValueError("device id, address and key are all needed")
        # One attempt each: retries are decided above, where a write can be read back first.
        self._dev = tinytuya.Device(
            device_id, address=address, local_key=local_key, version=version, persist=True,
            connection_timeout=timeout, connection_retry_limit=1, connection_retry_delay=0,
            send_retry_limit=0, port=port)
        self._persist, self._last = persist, time.monotonic()
        self._dev.set_dpsUsed({str(n): None for n in (101, 104, 106, 108, 115, 117, 118)})

    @staticmethod
    def _check(reply, what: str) -> None:
        if isinstance(reply, dict) and "Err" in reply:
            code = str(reply["Err"])
            kind = KeyRefused if code == KEY_OR_VERSION else LinkError
            raise kind(f"{what}: {reply.get('Error', 'error')} ({code})", code)

    def _fresh(self) -> None:
        """Before a call: hang up first if the last one is too long ago for the ITC to be still there."""
        if not self._persist and time.monotonic() - self._last > BURST_S:
            self._dev.close()

    def _ask(self, call, what: str) -> dict:
        try:
            reply = call()
        except OSError as err:
            raise LinkError(f"{what}: {err}") from err
        finally:
            self._last = time.monotonic()
        self._check(reply, what)
        dps = reply.get("dps") if isinstance(reply, dict) else None
        return dps if isinstance(dps, dict) else {}

    def status(self) -> dict[int, object]:
        # On an open connection the unit also sends a value by itself when it changes, and such a
        # message can arrive in place of the answer: go on listening until the answer is whole.
        self._fresh()
        dps = self._ask(self._dev.status, "status")
        for _ in range(3):
            if NEEDED <= dps.keys():
                break
            dps = {**dps, **self._ask(self._dev.receive, "status")}
        if not dps:
            raise LinkError("status: empty reply", "empty")
        return {int(k): v for k, v in dps.items()}

    def write(self, dps: dict[int, object]) -> None:
        self._fresh()
        try:
            reply = self._dev.set_multiple_values({str(k): v for k, v in dps.items()})
        except OSError as err:
            raise LinkError(f"write: {err}") from err
        finally:
            self._last = time.monotonic()
        self._check(reply, "write")  # None is normal: acknowledged, nothing to say

    def close(self) -> None:
        self._dev.close()
