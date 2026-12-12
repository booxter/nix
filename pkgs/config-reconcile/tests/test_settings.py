from config_reconcile import Object, difference, overlay


def test_nested_update_preserves_unmanaged_values() -> None:
    current: Object = {"options": {"future": 1, "enabled": True}, "tags": ["x"]}
    desired: Object = {"options": {"enabled": False}, "tags": []}
    updated = overlay(current, difference(current, desired))
    assert updated == {"options": {"future": 1, "enabled": False}, "tags": []}
    assert difference(updated, desired) == {}
    assert current["tags"] == ["x"]
