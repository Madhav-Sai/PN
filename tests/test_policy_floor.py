"""The database's copy of the executable policy rules (migration 0043) must match the
Python policy, or the floor would refuse allowed work or allow refused work."""

import importlib.util
from pathlib import Path

from packages.domain.policy import RULES, ActionClass

MIGRATION = Path(__file__).parents[1] / "migrations/versions/0043_review_fixes.py"


def test_floor_rules_match_the_python_policy():
    spec = importlib.util.spec_from_file_location("_floor", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    floor = {
        action: (frozenset(roles.strip("{}").split(",")), activity, targets, approval)
        for action, roles, activity, targets, approval in module.FLOOR_RULES
    }
    executable = {
        action.value: (
            frozenset(role.value for role in rule.roles),
            rule.activity.value if rule.activity else None,
            rule.needs_targets,
            rule.approval,
        )
        for action, rule in RULES.items()
        if rule.enabled and rule.action_class <= ActionClass.A2
    }
    assert floor == executable
