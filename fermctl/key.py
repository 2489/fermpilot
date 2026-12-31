"""The ITC's device id and local key, fetched once from your own Smart Life account:  python -m fermctl.bench key

Through Tuya's own library (tuya-device-sharing-sdk, pinned in requirements-key.txt) and the same QR sign-in, with the same
public app registration, as Home Assistant's Tuya integration: no developer account, and nobody else's tool. It asks for the
list of devices and for nothing else, ends the sign-in when it is done, and keeps no token. The key is saved, never shown.
The registration is Home Assistant's, not ours, and Tuya can close it to others at any time: docs/bench.md, The key by another way.
Only the bench tests need this; the logger's own Python does not even have the library.
"""

import logging
import time

CLIENT_ID = "HA_3y9q4ak7g4ephrvke"       # Home Assistant's registration with Tuya; public, and no secret
SCHEMA = "haauthorize"
TOKEN = ("t", "uid", "expire_time", "access_token", "refresh_token")
WAIT_S = 150


class NoKey(Exception):
    """It did not work; the text says why."""


def show_qr(text: str) -> None:
    import qrcode
    qr = qrcode.QRCode(border=2)
    qr.add_data(text)
    qr.make(fit=True)
    qr.print_ascii(invert=True)          # light on dark, as a phone expects it in a dark window


def sign_in(user_code: str, show, sleep=time.sleep, wait_s: float = WAIT_S):
    from tuya_sharing import LoginControl, Manager
    logging.getLogger("tuya_sharing").disabled = True          # at its liveliest it writes keys and tokens
    control = LoginControl()
    answer = control.qr_code(CLIENT_ID, SCHEMA, user_code)
    if not answer.get("success"):
        raise NoKey(f"Tuya does not take that user code ({answer.get('code')}: {answer.get('msg')})")
    token = answer["result"]["qrcode"]
    show(f"smartlife--qrLogin?token={token}")
    for _ in range(max(1, round(wait_s / 2))):
        done, info = control.login_result(token, CLIENT_ID, user_code)
        if done:
            return Manager(CLIENT_ID, user_code, info["terminal_id"], info.get("endpoint") or info["end_point"], {k: info.get(k) for k in TOKEN}, None)
        sleep(2)
    raise NoKey("nobody confirmed the sign-in in time. Run it again, and scan at once")


def devices(manager) -> list[dict]:
    """Id, name and key of every device of the account."""
    found = {}
    for home in manager.home_repository.query_homes():
        answer = manager.customer_api.get("/v1.0/m/life/ha/home/devices", {"homeId": home.id}) or {}
        for d in answer.get("result") or []:
            found[d["id"]] = {"id": d["id"], "name": d.get("name") or "without a name", "key": d.get("local_key") or ""}
    return list(found.values())


def fetch(user_code: str, show=show_qr, sleep=time.sleep) -> list[dict]:
    try:
        manager = sign_in(user_code, show, sleep)
    except ImportError as err:
        raise NoKey(f"{err.name} is missing: pip install -r requirements-key.txt") from None
    except (OSError, KeyError, ValueError) as err:             # requests' errors are OSErrors; their text can hold an address with a token
        raise NoKey(f"the sign-in failed ({type(err).__name__}). Is there internet?") from None
    try:
        return devices(manager)
    except Exception as err:
        raise NoKey(f"signed in, but the list of devices did not come ({type(err).__name__})") from None
    finally:
        try:
            manager.user_repository.unload(manager.terminal_id)
        except Exception:                # it runs out by itself; nothing of it is kept here
            print("Tuya did not confirm that the sign-in has ended; it runs out by itself, and nothing of it is kept here.")
