"""Enumerate local USB devices without opening them; bounded ONVIF discovery."""

import os
import socket
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, urlsplit


def usb_devices():
    if os.name == "nt":
        import cv2
        from cv2_enumerate_cameras import enumerate_cameras

        return [
            {"index": c.index % 100, "name": c.name, "path": c.path or ""}
            for c in enumerate_cameras(cv2.CAP_DSHOW)
        ]
    devices = []
    for path in sorted(Path("/sys/class/video4linux").glob("video*")):
        try:
            devices.append(
                {
                    "index": int(path.name[5:]),
                    "name": (path / "name").read_text().strip(),
                    "path": str(Path("/dev") / path.name),
                }
            )
        except (ValueError, OSError):
            continue
    return devices


def parse_probe(payload, peer):
    if len(payload) > 65536:
        return []
    try:
        tree = ET.fromstring(payload)
    except ET.ParseError:
        return []
    result = []
    for match in tree.iter():
        if match.tag.rsplit("}", 1)[-1] != "ProbeMatch":
            continue
        fields = {node.tag.rsplit("}", 1)[-1]: node.text or "" for node in match.iter()}
        name = "ONVIF camera"
        for scope in fields.get("Scopes", "").split():
            prefix = "onvif://www.onvif.org/name/"
            if scope.startswith(prefix):
                name = unquote(scope[len(prefix) :])[:100]
        for address in fields.get("XAddrs", "").split():
            parsed = urlsplit(address)
            if parsed.scheme in {"http", "https"} and parsed.hostname == peer:
                result.append({"name": name, "address": peer, "service": address})
    return result


def network_devices(timeout=2.0):
    message = f"""<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"
    xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing"
    xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"
    xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><s:Header>
    <a:MessageID>uuid:{uuid.uuid4()}</a:MessageID>
    <a:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</a:To>
    <a:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</a:Action>
    </s:Header><s:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types>
    </d:Probe></s:Body></s:Envelope>""".encode()
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        sock.settimeout(0.2)
        sock.sendto(message, ("239.255.255.250", 3702))
        end = time.monotonic() + min(5, max(0.2, timeout))
        while time.monotonic() < end:
            try:
                payload, peer = sock.recvfrom(65536)
            except TimeoutError:
                continue
            for device in parse_probe(payload, peer[0]):
                found[device["service"]] = device
    return list(found.values())
