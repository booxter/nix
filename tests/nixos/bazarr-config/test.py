# ruff: noqa: F821
# The NixOS driver supplies machine.
import json

machine.start()
machine.wait_for_unit("bazarr.service")
machine.succeed("echo fixture-password > /run/subtitle-password")
# The first invocation must survive startup, including generation of the API key.
assert machine.execute("bazarr-config-preview")[0] == 2
machine.succeed("systemctl start bazarr-config")
machine.succeed("bazarr-config-preview")
output = machine.succeed("bazarr-config-export")
assert "bazarr-test-key" not in output
assert "fixture-user" not in output
assert "fixture-password" not in output
state = json.loads(output)
assert state["settings"]["general"]["minimum_score"] == 83
assert state["languages"] == ["cs", "en"]
assert state["profiles"]["Managed"]["items"][1]["id"] == 4
machine.succeed("echo rotated-password > /run/subtitle-password")
assert machine.execute("bazarr-config-preview")[0] == 2
machine.succeed("systemctl start bazarr-config")
machine.succeed("systemctl restart bazarr")
machine.succeed("bazarr-config-preview")
