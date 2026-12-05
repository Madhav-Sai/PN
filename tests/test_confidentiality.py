"""P-10: no external model transmission by default."""

import ast
from pathlib import Path

from packages.ai.router import ModelRouter

ROOT = Path(__file__).resolve().parents[1]


def test_the_default_router_has_no_cloud_slot():
    router = ModelRouter()
    assert router.cloud is None
    assert router.cloud_enabled is False


def test_no_production_code_wires_a_cloud_model():
    """Every ModelRouter built outside tests passes no cloud provider or flag."""
    offenders = []
    for path in [*ROOT.glob("apps/**/*.py"), *ROOT.glob("packages/**/*.py")]:
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and getattr(node.func, "id", getattr(node.func, "attr", None))
                == "ModelRouter"
            ):
                # Positional extras, named cloud arguments or **kwargs (P-10 review).
                if len(node.args) > 1 or any(
                    k.arg in ("cloud", "cloud_enabled", None) for k in node.keywords
                ):
                    offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert offenders == []


def test_the_api_settings_offer_no_cloud_model_switch():
    source = (ROOT / "apps/api/main.py").read_text().lower()
    for word in ("anthropic", "openai", "cloud_enabled=true", "api_key"):
        assert word not in source, word


def test_a_cloud_slot_cannot_be_added_after_construction():
    """P-10 review: setting the attributes later is refused, not just unlisted."""
    import pytest

    router = ModelRouter()
    with pytest.raises(AttributeError):
        router.cloud = object()  # type: ignore[misc]
    with pytest.raises(AttributeError):
        router.cloud_enabled = True  # type: ignore[misc]
    assert router.cloud is None and router.cloud_enabled is False
