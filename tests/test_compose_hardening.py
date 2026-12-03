"""Pin the deployment hardening in compose.yaml (M7-02)."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = yaml.safe_load((ROOT / "compose.yaml").read_text())
SERVICES = COMPOSE["services"]
INTERNAL = {
    name for name, net in COMPOSE["networks"].items() if (net or {}).get("internal")
}


def dockerfile_user(service: dict) -> str | None:
    build = service.get("build")
    if not build:
        return None
    path = ROOT / build.get("context", ".") / build.get("dockerfile", "Dockerfile")
    users = re.findall(r"(?m)^USER\s+(\S+)", path.read_text())
    return users[-1] if users else None


def test_every_service_runs_as_a_non_root_user():
    for name, service in SERVICES.items():
        user = service.get("user") or dockerfile_user(service)
        assert user and user.split(":")[0] not in ("root", "0"), name


def test_every_service_drops_capabilities_and_privileges_and_is_read_only():
    for name, service in SERVICES.items():
        assert service.get("cap_drop") == ["ALL"], name
        assert service.get("read_only") is True, name
        assert "no-new-privileges:true" in service.get("security_opt", []), name


def test_only_the_web_entry_point_publishes_a_port_and_only_on_loopback():
    for name, service in SERVICES.items():
        ports = service.get("ports", [])
        if name != "web":
            assert not ports, name
        for port in ports:
            assert str(port).startswith("127.0.0.1:"), port


def test_back_end_services_have_no_route_out():
    assert "services" in INTERNAL
    for name in ("db", "api"):
        assert set(SERVICES[name]["networks"]) <= INTERNAL, name
    assert SERVICES["parser"]["network_mode"] == "none"


def test_the_web_server_can_reach_the_private_api():
    assert "services" in SERVICES["web"]["networks"]
    assert "services" in SERVICES["api"]["networks"]
