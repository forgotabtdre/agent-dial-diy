"""USB and Wi-Fi transports to the dial. See firmware/agent_dial/secure_link.h."""
import hashlib
import hmac
import os
import socket
import struct
import sys

import serial
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from serial.tools import list_ports

PORT = 7333


def boards():
    """[(serial number, port)] of what may be a dial. Every board with this kind of chip has the same USB id."""
    return [((p.serial_number or p.device).upper(), p.device) for p in list_ports.comports() if (p.vid, p.pid) == (0x303A, 0x1001)]


def find_port(want_serial=""):
    return next((port for serial, port in boards() if not want_serial or serial == want_serial.upper()), None)


class _Port(serial.Serial):
    """Opens without restarting the dial. macOS raises both control lines on opening, and RTS alone is the chip's
    reset signal, so RTS has to drop before DTR; pyserial drops DTR first."""

    def _update_dtr_state(self):
        if sys.platform != "win32":
            self._update_rts_state()
        super()._update_dtr_state()


class UsbLink:
    kind = "USB"

    def __init__(self, name):
        port = _Port()
        port.port, port.baudrate, port.timeout, port.write_timeout = name, 115200, 0.5, 2
        port.dtr = port.rts = False      # opening must not reset the board
        port.open()
        self.port, self.where, self.buf = port, name, b""

    def send(self, line):
        self.port.write(line.encode() + b"\n")

    def receive(self):
        """Complete lines, possibly none. Raises OSError when unplugged."""
        try:
            self.buf += self.port.read(self.port.in_waiting or 1)
        except TypeError as e:           # pyserial, when closed mid-read
            raise OSError("closed") from e
        *lines, self.buf = self.buf.split(b"\n")
        return lines

    def close(self):
        self.port.close()


class WifiLink:
    kind = "Wi-Fi"

    def __init__(self, host, key, port=PORT):
        self.where, self.buf = host, b""
        self.sock = socket.create_connection((host, port), timeout=3)
        try:
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            mine = os.urandom(16)
            self.sock.sendall(b"ADL1" + mine)
            theirs = b""
            while len(theirs) < 16:
                part = self.sock.recv(16 - len(theirs))
                if not part:
                    raise OSError("dial refused the connection")
                theirs += part
        except OSError:
            self.sock.close()
            raise
        derive = lambda tag: AESGCM(hmac.new(key, tag + mine + theirs, hashlib.sha256).digest())
        self.tx, self.rx = derive(b"pc->dial"), derive(b"dial->pc")
        self.tx_n = self.rx_n = 0
        self.sock.settimeout(0.5)

    def send(self, line):
        sealed = self.tx.encrypt(struct.pack(">IQ", 0, self.tx_n), line.encode(), None)
        self.tx_n += 1
        self.sock.sendall(struct.pack(">H", len(sealed)) + sealed)

    def receive(self):
        try:
            part = self.sock.recv(4096)
        except TimeoutError:
            return []
        if not part:
            raise OSError("closed")
        self.buf += part
        out = []
        while len(self.buf) >= 2:
            n = struct.unpack(">H", self.buf[:2])[0]
            if len(self.buf) < n + 2:
                break
            try:
                out.append(self.rx.decrypt(struct.pack(">IQ", 0, self.rx_n), self.buf[2:n + 2], None))
            except Exception as e:
                raise OSError("message failed authentication") from e
            self.rx_n += 1
            self.buf = self.buf[n + 2:]
        return out

    def close(self):
        self.sock.close()
