"""Ограничивает вход системного помощника шаблоном десктопного клиента."""

import ipaddress
import json
import re
import sys

from .configgen import build_singbox_config

MAX_BYTES = 256 * 1024
MAX_BYPASS = 1024
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.I)


def _token(value: str, pattern: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError
    return value


def _ip(value: str) -> str:
    address, separator, zone = value.partition("%")
    parsed = ipaddress.ip_address(address)
    if separator:
        if parsed.version != 6:
            raise ValueError
        _token(zone, r"[a-zA-Z0-9_.-]{1,15}")
    return value


def _host(value: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 254:
        raise ValueError
    try:
        return _ip(value)
    except ValueError:
        pass
    domain = value.removesuffix(".").encode("idna").decode("ascii")
    if len(domain) > 253 or not all(_LABEL.fullmatch(s) for s in domain.split(".")):
        raise ValueError
    return value


def _rebuild(config: dict) -> dict:
    outbound = config["outbounds"][0]
    tls = outbound["tls"]
    reality = tls["reality"]
    port = outbound["server_port"]
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError
    server = {
        "host": _host(outbound["server"]),
        "port": port,
        # sing-box также поддерживает именованные VLESS ID, например user@example.org.
        "uuid": _token(outbound["uuid"], r"[\w.@%~!$&'()*+,;=:-]{1,255}"),
        "flow": _token(outbound.get("flow", ""), r"(?:xtls-rprx-vision)?"),
        "sni": "" if tls["server_name"] == "" else _host(tls["server_name"]),
        "fp": _token(tls["utls"]["fingerprint"], r"[a-zA-Z0-9_-]{1,64}"),
        "pbk": _token(reality["public_key"], r"[A-Za-z0-9_-]{43}=?"),
        "sid": _token(reality["short_id"], r"(?:[a-fA-F0-9]{2}){0,8}"),
    }

    rules = config["route"]["rules"]
    bypass = []
    if len(rules) > 1:
        for field in ("domain_suffix", "ip_cidr"):
            entries = rules[1].get(field, [])
            if not isinstance(entries, list) or len(bypass) + len(entries) > MAX_BYPASS:
                raise ValueError
            for entry in entries:
                if not isinstance(entry, str) or not 1 <= len(entry) <= 253:
                    raise ValueError
                if field == "domain_suffix":
                    if not all(_LABEL.fullmatch(s) for s in entry.split(".")):
                        raise ValueError
                else:
                    if "%" in entry:
                        raise ValueError
                    ipaddress.ip_network(entry, strict=False)
                    # GUI также записывает одиночные IPv6-адреса с маской /32.
                    # Вернём генератору адрес в исходной форме.
                    entry = entry.removesuffix("/32")
                bypass.append(entry)

    trusted = build_singbox_config(
        server,
        exclude_lan="route_exclude_address" in config["inbounds"][0],
        bypass=bypass,
        direct_dns=_ip(config["dns"]["servers"][1]["address"]),
    )
    # В Python True == 1. Сравнение JSON проверяет также исходные типы полей.
    if json.dumps(config, sort_keys=True) != json.dumps(trusted, sort_keys=True):
        raise ValueError
    return trusted


def main() -> int:
    """Читает ограниченный JSON из stdin, выдаёт пересобранный конфиг в stdout."""
    try:
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError
        trusted = _rebuild(json.loads(raw))
    except (
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        RecursionError,
    ):
        print("Недопустимая конфигурация CyberX VPN.", file=sys.stderr)
        return 1
    json.dump(trusted, sys.stdout)
    return 0
