"""Talks to the lamp: pairing, settings over HTTP and live frames over UDP."""
import http.client
import json
import re
import socket
import struct
import time

import numpy as np

HTTP_PORT = 16021
UDP_PORT = 60222
LEDS_PER_PACKET = 150  # keeps each packet below the usual 1500 byte network limit
LED_DTYPE = np.dtype([("id", ">u2"), ("rgb", "u1", 3), ("white", "u1"), ("time", ">u2")])
WARM_WHITE = (255, 150, 70)


class Problem(Exception):
    """Something the person can fix, with a message they can act on."""


class LampError(Exception):
    def __init__(self, status):
        super().__init__(f"the lamp answered with HTTP {status}")
        self.status = status


NETWORK_ERRORS = (OSError, LampError, ValueError, http.client.HTTPException)


class _Response(http.client.HTTPResponse):
    """The lamp may send a 204 reply that carries a body, which http.client would drop."""

    def begin(self):
        super().begin()
        size = self.headers.get("Content-Length", "0")
        if self.status == 204 and size.isdigit() and int(size) > 0:
            self.length = int(size)


def request(ip, method, path, body=None, timeout=3):
    conn = http.client.HTTPConnection(ip, HTTP_PORT, timeout=timeout)
    conn.response_class = _Response
    try:
        payload = json.dumps(body) if body is not None else None
        headers = {"Content-Type": "application/json"} if payload else {}
        conn.request(method, f"/api/v1/{path}", payload, headers)
        reply = conn.getresponse()
        raw = reply.read()
        if reply.status >= 300:
            raise LampError(reply.status)
        return json.loads(raw) if raw.strip() else None
    finally:
        conn.close()


def scene_name(answer):
    """The scene in an answer, or "" if it holds no name.

    Firmware 5.2 wraps the plain text that older firmware sends in an object: {"select": "Cozy Glow"}.
    """
    if isinstance(answer, dict):
        answer = answer.get("select", answer.get("animName"))
    return answer if isinstance(answer, str) else ""


def packets(rgb):
    """Encode an (N, 3) uint8 array as stream control packets with no fade time."""
    leds = np.zeros(len(rgb), LED_DTYPE)
    leds["id"] = np.arange(len(rgb))
    leds["rgb"] = rgb
    for i in range(0, len(leds), LEDS_PER_PACKET):
        part = leds[i:i + LEDS_PER_PACKET]
        yield struct.pack(">H", len(part)) + part.tobytes()


class Lamp:
    def __init__(self, ip, token):
        self.ip, self.token = ip, token
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def _call(self, method, path, body=None):
        return request(self.ip, method, f"{self.token}/{path}", body)

    def _ask(self, path):
        """What the lamp answers, or None if its firmware has nothing readable there."""
        try:
            return self._call("GET", path)
        except ValueError:
            return None
        except LampError as err:
            if err.status != 404:
                raise
            return None

    def info(self):
        info = self._call("GET", "")
        return info if isinstance(info, dict) else {}

    def led_count(self):
        answer = self._ask("length")
        count = answer.get("numLEDs") if isinstance(answer, dict) else answer
        if not isinstance(count, int) or count < 1:
            raise Problem("The lamp didn't say how many LEDs it has. "
                          "Update its firmware in the Nanoleaf app, then press Start again.")
        return count

    def scene(self):
        """Name of the current scene, or "" if the lamp names none.

        While a program controls the lamp live, the name starts with * or is empty, depending on the firmware.
        """
        return scene_name(self._ask("effects/select"))

    def is_on(self):
        """True or False, or None if the lamp doesn't say. The button on its cable counts too."""
        answer = self._ask("state/on")
        while isinstance(answer, dict):  # {"on": {"value": true}}, or only the inner part
            answer = answer.get("on", answer.get("value"))
        return answer if isinstance(answer, bool) else None

    def power(self, on):
        self._call("PUT", "state", {"on": {"value": on}})

    def show_scene(self, name):
        self._call("PUT", "effects", {"select": name})

    def take_control(self):
        self._call("PUT", "effects", {"write": {
            "command": "display", "animType": "extControl", "extControlVersion": "v2"}})

    def send(self, rgb):
        for packet in packets(rgb):
            try:
                self.udp.sendto(packet, (self.ip, UDP_PORT))
            except OSError:
                pass  # Wi-Fi dropped for a moment, the next frame may get through

    def close(self):
        self.udp.close()


# ---------------------------------------------------------------- finding and pairing

def neighbours(ip):
    prefix = ip.rsplit(".", 1)[0]
    return [f"{prefix}.{n}" for n in range(1, 255)]


def own_address():
    """This PC's address on the home network. Nothing is sent, the socket only picks a route."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]


def _answers(ip):
    try:
        socket.create_connection((ip, HTTP_PORT), timeout=0.7).close()
        return ip
    except OSError:
        return None


def discover(near):
    """Addresses on the local network that look like a Nanoleaf light."""
    from concurrent.futures import ThreadPoolExecutor  # rarely needed, so it only takes memory then

    with ThreadPoolExecutor(64) as pool:
        return [ip for ip in pool.map(_answers, neighbours(near)) if ip]


def connect(config, save):
    """Return a working Lamp, looking around if the router gave it a new address."""
    lamp = Lamp(config["ip"], config["token"])
    try:
        return lamp, lamp.info()
    except OSError:
        pass
    except LampError:
        lamp.close()
        raise
    for ip in discover(config["ip"]):
        lamp.ip = ip
        try:
            info = lamp.info()
        except NETWORK_ERRORS:
            continue
        save({**config, "ip": ip})
        return lamp, info
    lamp.close()
    raise Problem("Couldn't find the lamp. Check that it's plugged in and on the same Wi-Fi as this PC.")


def pair(addresses, wait, cancelled=lambda: False):
    """Ask the lights for an access key until one opens its 30 second pairing window."""
    end = time.monotonic() + wait
    while time.monotonic() < end and not cancelled():
        for ip in addresses:
            try:
                reply = request(ip, "POST", "new")
            except NETWORK_ERRORS:
                continue
            if isinstance(reply, dict) and reply.get("auth_token"):
                return {"ip": ip, "token": reply["auth_token"]}
        time.sleep(0.8)
    return None


# ---------------------------------------------------------------- asking for help

PUBLIC = {"model", "firmwareVersion", "hardwareVersion", "manufacturer"}
PRIVATE_LABEL = re.compile("serial|token|key|mac|addr|host|ssid|id$", re.IGNORECASE)
ADDRESS = r"(?:\d{1,3}\.){3}\d{1,3}|(?:[0-9a-f]{0,4}[:-]){4,}[0-9a-f]{0,4}|\b[0-9a-f]{12}\b"


def _hide(answer, private):
    """The same answer without what matches private."""
    if isinstance(answer, dict):
        return {private.sub("(hidden)", key): "(hidden)" if PRIVATE_LABEL.search(key) else _hide(value, private)
                for key, value in answer.items()}
    if isinstance(answer, list):
        return [_hide(value, private) for value in answer]
    return private.sub("(hidden)", answer) if isinstance(answer, str) else answer


def report(config):
    """What the lamp answers, to send to someone who helps. It only reads, and hides whose lamp it is."""
    lamp, info = connect(config, lambda new: None)

    def raw(path):
        try:
            return lamp._call("GET", path)
        except LampError as err:
            return str(err)
        except NETWORK_ERRORS as err:  # text that isn't JSON, or only the kind of error, whose text can hold the key
            return getattr(err, "doc", type(err).__name__)

    answers = {"length": raw("length"), "scene": raw("effects/select")}
    lamp.close()
    known = {value for key, value in info.items() if key not in PUBLIC and value and isinstance(value, str)}
    known |= {config["token"], config["ip"], lamp.ip}
    private = "|".join([*map(re.escape, sorted(known, key=len, reverse=True)), ADDRESS])
    return {"model": info.get("model"), "firmware": info.get("firmwareVersion"),
            **_hide(answers, re.compile(private, re.IGNORECASE))}
