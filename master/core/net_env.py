"""Dynamic LAN/host environment discovery helpers (zero hardcoded personal IPs or usernames)."""

from __future__ import annotations

import getpass
import ipaddress
import os
import socket
from functools import lru_cache
from typing import Any, Iterable, Mapping


@lru_cache(maxsize=1)
def detect_local_ip(fallback: str = "127.0.0.1") -> str:
    """Detect primary LAN IPv4 address without sending external packets."""
    env_ip = os.environ.get("RACKMASTER_HOST_IP", "").strip()
    if env_ip:
        return env_ip
    for probe in ("1.1.1.1", "8.8.8.8", "10.255.255.255"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(0.3)
                s.connect((probe, 80))
                ip = s.getsockname()[0]
                if ip and not ip.startswith("127."):
                    return ip
        except OSError:
            continue
    return fallback


@lru_cache(maxsize=1)
def detect_local_cidr(fallback: str = "192.168.1.0/24") -> str:
    """Derive a /24 LAN CIDR from the host's primary IPv4 address."""
    env_cidr = os.environ.get("RACKMASTER_LAN_CIDR", "").strip()
    if env_cidr:
        return env_cidr
    ip = detect_local_ip("")
    if ip:
        try:
            net = ipaddress.IPv4Network(f"{ip}/24", strict=False)
            return str(net)
        except ValueError:
            pass
    return fallback


def detect_default_gateway(fallback: str = "192.168.1.1") -> str:
    """Guess typical .1 gateway on the detected LAN subnet."""
    env_gw = os.environ.get("RACKMASTER_GATEWAY_IP", "").strip()
    if env_gw:
        return env_gw
    ip = detect_local_ip("")
    if ip and "." in ip:
        parts = ip.split(".")
        if len(parts) == 4:
            return f"{parts[0]}.{parts[1]}.{parts[2]}.1"
    return fallback


def detect_default_user(fallback: str = "pi") -> str:
    """Return configured default SSH user or current OS user."""
    env_u = os.environ.get("RACKMASTER_DEFAULT_SSH_USER", "").strip()
    if env_u:
        return env_u
    try:
        u = getpass.getuser()
        if u and u not in ("root", "SYSTEM"):
            return u
    except Exception:
        pass
    return fallback


def find_node_ip(
    devices: Iterable[Mapping[str, Any]] | Mapping[str, Mapping[str, Any]] | None,
    keywords: Iterable[str],
    fallback: str = "",
) -> str:
    """Locate a configured node IP by id/name/role keyword."""
    if not devices:
        return fallback
    items = devices.values() if isinstance(devices, Mapping) else devices
    kws = [k.lower() for k in keywords if k]
    for d in items:
        if not isinstance(d, Mapping):
            continue
        hay = " ".join(
            str(d.get(k, "") or "") for k in ("id", "name", "role", "type", "description")
        ).lower()
        if any(kw in hay for kw in kws):
            ip = str(d.get("ip", "") or "").strip()
            if ip:
                return ip
    return fallback
