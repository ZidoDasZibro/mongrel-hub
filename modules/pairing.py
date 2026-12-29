"""Pairing URLs and QR codes for other devices."""
from __future__ import annotations

import io
import ipaddress
import os
import socket
import sys

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

router = APIRouter()
URL = "http://mongrel-hub.local"


def _lan_ip():
    configured = os.getenv("MONGREL_LAN_IP", "").strip()
    if configured:
        try:
            return str(ipaddress.IPv4Address(configured))
        except ValueError:
            pass
    # Connecting a UDP socket selects the outgoing interface without sending data.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
            addr = ipaddress.IPv4Address(ip)
            if not (addr.is_loopback or addr.is_unspecified or addr.is_link_local):
                return ip
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ipaddress.IPv4Address(ip).is_loopback:
                return ip
    except OSError:
        pass
    return None


def _urls():
    port = os.getenv("MONGREL_PORT", "80")
    for i, arg in enumerate(sys.argv[1:], 1):
        if arg == "--port" and i + 1 < len(sys.argv):
            port = sys.argv[i + 1]
        elif arg.startswith("--port="):
            port = arg.split("=", 1)[1]
    suffix = ""
    try:
        p = int(port)
        if p != 80 and 0 < p <= 65535:
            suffix = ":%d" % p
    except ValueError:
        pass
    ip = _lan_ip()
    return {
        "url": URL,
        "lan_url": ("http://%s%s" % (ip, suffix)) if ip else None,
    }


@router.get("/url")
def pairing_url():
    return _urls()


@router.get("/qr")
def pairing_qr(lan: bool = Query(False, description="Encode the LAN IP address instead of mongrel-hub.local")):
    urls = _urls()
    target = urls["lan_url"] if lan else urls["url"]
    if not target:
        raise HTTPException(503, "No LAN IP address could be detected.")
    try:
        import qrcode
        from qrcode.image.pil import PilImage
        import PIL  # noqa: F401
    except ImportError:
        raise HTTPException(501, 'QR code generation requires the qrcode and Pillow packages. Install with: pip install "qrcode[pil]"')
    try:
        image = qrcode.make(target, image_factory=PilImage)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
    except Exception as e:
        raise HTTPException(500, "Could not generate QR code (%s)." % type(e).__name__)
    return Response(content=buffer.getvalue(), media_type="image/png",
                    headers={"Cache-Control": "no-store"})
