"""What the two programs tell systemd (sd_notify): ready, alive, what they are doing."""

import os
import socket


def notify(text: str) -> None:
    address = os.environ.get("NOTIFY_SOCKET")
    if address:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.sendto(text.encode(), "\0" + address[1:] if address[0] == "@" else address)
