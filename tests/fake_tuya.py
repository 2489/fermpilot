"""A SimItc behind a real socket that speaks Tuya's local protocol 3.4, to test TuyaDriver and tinytuya itself."""

import hmac
import json
import os
import socket
import struct
import threading
from hashlib import sha256

from tinytuya.core import command_types as ct
from tinytuya.core import header as h
from tinytuya.core.crypto_helper import AESCipher
from tinytuya.core.message_helper import TuyaMessage, pack_message, parse_header, unpack_message

HEAD = struct.calcsize(h.MESSAGE_HEADER_FMT_55AA)


class FakeTuya(threading.Thread):
    def __init__(self, unit, key: str):
        super().__init__(daemon=True)
        self.unit, self.key = unit, key.encode()
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        self.sessions = 0
        self.controls: list[dict] = []
        self.silent_after_control = False    # takes the write, never answers it
        self.chatty = False                  # sends a changed value just before each answer
        self.start()

    def run(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            self.conn = conn
            with conn:
                try:
                    self._serve(conn)
                except (OSError, EOFError):
                    pass

    def _message(self, conn, key):
        def exactly(n):
            data = b""
            while len(data) < n:
                part = conn.recv(n - len(data))
                if not part:
                    raise EOFError
                data += part
            return data
        head = exactly(HEAD)
        info = parse_header(head)
        msg = unpack_message(head + exactly(info.total_length - HEAD), hmac_key=key, header=info, no_retcode=True)
        if not msg.crc_good:
            raise EOFError                   # wrong key: the unit hangs up
        return msg.cmd, AESCipher(key).decrypt(msg.payload, False, decode_text=False)

    def _send(self, conn, key, cmd, payload: bytes):
        body = b"\0\0\0\0" + (AESCipher(key).encrypt(payload, False) if payload else b"")
        conn.sendall(pack_message(TuyaMessage(0, cmd, 0, body, 0, True, h.PREFIX_55AA_VALUE, None), hmac_key=key))

    def _serve(self, conn):
        cmd, local = self._message(conn, self.key)
        if cmd != ct.SESS_KEY_NEG_START:
            return
        remote = os.urandom(16)
        self._send(conn, self.key, ct.SESS_KEY_NEG_RESP, remote + hmac.new(self.key, local, sha256).digest())
        cmd, proof = self._message(conn, self.key)
        if cmd != ct.SESS_KEY_NEG_FINISH or proof[:32] != hmac.new(self.key, remote, sha256).digest():
            return
        key = AESCipher(self.key).encrypt(bytes(a ^ b for a, b in zip(local, remote)), False, pad=False)
        self.sessions += 1
        while True:
            cmd, payload = self._message(conn, key)
            self.unit.catch_up()
            if cmd in (ct.DP_QUERY, ct.DP_QUERY_NEW):
                if self.chatty:
                    self._push(conn, key, {"104": self.unit.data_points()[104]})
                self._send(conn, key, cmd, json.dumps(
                    {"dps": {str(k): v for k, v in self.unit.data_points().items()}}).encode())
            elif cmd in (ct.CONTROL, ct.CONTROL_NEW):
                dps = json.loads(payload[payload.index(b"{"):])["data"]["dps"]
                self.controls.append(dps)
                self.unit.set_data_points({int(k): v for k, v in dps.items()})
                if self.silent_after_control:
                    continue
                self._send(conn, key, cmd, b"")
                self._push(conn, key, dps)

    def _push(self, conn, key, dps):
        self._send(conn, key, ct.STATUS, b"3.4" + b"\0" * 12 + json.dumps(
            {"protocol": 4, "t": 0, "data": {"dps": dps}}).encode())

    def drop(self):
        """Hang up on whoever is connected."""
        self.conn.shutdown(socket.SHUT_RDWR)

    def stop(self):
        try:
            self.server.shutdown(socket.SHUT_RDWR)   # wakes the accept(), which close() alone does not
        except OSError:
            pass
        self.server.close()
