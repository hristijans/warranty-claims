import pytest

from commands.rulesets import UnsupportedRuleSetVersion, load_rule_set
from engine import RULESET_SCHEMA_VERSION, RuleSet


def test_loads_supported_version() -> None:
    stored = RuleSet().model_dump_json()
    assert load_rule_set(stored) == RuleSet()
    assert load_rule_set(RuleSet().model_dump(mode="json")).schema_version == RULESET_SCHEMA_VERSION


@pytest.mark.parametrize("version", [0, 2, 99, None, "1", True])
def test_refuses_other_versions_without_partial_load(version: object) -> None:
    with pytest.raises(UnsupportedRuleSetVersion):
        load_rule_set({"schema_version": version, "facts": [{"bogus": 1}]})


def test_refuses_non_object() -> None:
    with pytest.raises(UnsupportedRuleSetVersion):
        load_rule_set("[]")
