# ruff: noqa: F821
# NixOS test-driver globals and Nix-generated constants are prepended at evaluation.
import json


def reconcile(expected_changes):
    reconciler.succeed("systemctl start houndarr-reconcile.service")
    reconciler.succeed(
        "journalctl -u houndarr-reconcile.service -o cat -g 'Reconciled Houndarr instances' -n 1 "
        f"| grep -F 'Reconciled Houndarr instances: {expected_changes} changed.'"
    )


def saved_instance():
    rows = reconciler.succeed(
        "sqlite3 -readonly -json /var/lib/houndarr/houndarr.db "
        "'SELECT id, name, search_order, lidarr_search_mode, batch_size, cooldown_days, "
        "tag_filter_upgrade_exclude FROM instances'"
    )
    (instance,) = json.loads(rows)
    return instance


start_all()
arr.wait_for_unit("fake-lidarr.service")
arr.wait_for_open_port(9443)
reconciler.wait_for_unit("multi-user.target")

with subtest("declaration creates the instance"):
    reconcile(1)
    initial = saved_instance()
    assert initial["search_order"] == "random"
    assert initial["lidarr_search_mode"] == "artist_context"

with subtest("changed declaration updates the instance"):
    reconciler.succeed(f"{UPDATED_SYSTEM}/bin/switch-to-configuration test")
    reconcile(1)
    assert saved_instance() == {
        **initial,
        "name": "Music catalog",
        "batch_size": 7,
        "cooldown_days": 5,
        "tag_filter_upgrade_exclude": "archive",
    }

with subtest("unchanged declaration is idempotent"):
    reconcile(0)
