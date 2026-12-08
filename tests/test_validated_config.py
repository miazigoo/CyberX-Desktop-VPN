import io
import json

import pytest

from cyberx_vpn import validated_config
from cyberx_vpn.configgen import build_singbox_config


def profile(**changes):
    server = {
        "host": "vpn.example.org",
        "port": 443,
        "uuid": "00000000-0000-4000-8000-000000000001",
        "flow": "xtls-rprx-vision",
        "sni": "example.org",
        "fp": "chrome",
        "pbk": "AQIDBAUGBwgJCgsMDQ4PEBESExQVFhcYGRobHB0eHyA",
        "sid": "001122",
    }
    return {**server, **changes}


def run_filter(raw, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(raw)))
    code = validated_config.main()
    stdout, _ = capsys.readouterr()
    return code, stdout


@pytest.mark.parametrize(
    ("server", "dns", "exclude_lan"),
    [
        (profile(), "192.0.2.1", True),
        (
            profile(host="2001:db8::1", uuid="alice@example.org", sni="", sid=""),
            "fe80::1%enp1s0",
            False,
        ),
        (profile(host="сервер.example.", flow="", fp="random"), "2001:db8::2", False),
    ],
)
def test_gui_config_passes(server, dns, exclude_lan, monkeypatch, capsys):
    config = build_singbox_config(
        server,
        direct_dns=dns,
        exclude_lan=exclude_lan,
        bypass=["*.example.net", "192.0.2.1", "2001:db8::/64", "2001:db8::42"],
    )
    code, output = run_filter(json.dumps(config).encode(), monkeypatch, capsys)
    assert code == 0
    assert json.loads(output) == config


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("log", "output"), "custom.log"),
        (("route", "final"), "direct"),
        (("inbounds", 0, "interface_name"), "another0"),
        (("inbounds", 0, "auto_route"), 1),
        (("outbounds", 0, "server_port"), True),
        (("outbounds", 0, "server"), "unix:/invalid"),
        (("outbounds", 0, "uuid"), {"other": True}),
        (("outbounds", 0, "tls", "reality", "public_key"), "invalid"),
        (("outbounds", 0, "tls", "utls", "fingerprint"), ["chrome"]),
        (("dns", "servers", 1, "address"), "https://example.org/dns-query"),
        (("dns", "servers", 1, "address"), "fe80::1%invalid/zone"),
        (("route", "rules", 1, "domain_suffix"), ["[invalid]"]),
        (
            ("route", "rules", 1, "domain_suffix"),
            ["ok.org"] * (validated_config.MAX_BYPASS + 1),
        ),
    ],
)
def test_changes_outside_vpn_profile_rejected(path, value, monkeypatch, capsys):
    config = build_singbox_config(profile(), bypass=["example.net"])
    target = config
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value
    assert run_filter(json.dumps(config).encode(), monkeypatch, capsys) == (1, "")


@pytest.mark.parametrize(
    "raw", [b"{}", b"[" * 2000, b" " * (validated_config.MAX_BYTES + 1)]
)
def test_invalid_input_never_outputs_partial_config(raw, monkeypatch, capsys):
    assert run_filter(raw, monkeypatch, capsys) == (1, "")
