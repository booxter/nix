import json
import subprocess

import pytest
from flake_input_update_summary import app


def github_lock(revision, owner="example", repo="project"):
    return {
        "lastModified": 1,
        "narHash": f"sha256-{revision}",
        "owner": owner,
        "repo": repo,
        "rev": revision,
        "type": "github",
    }


def lock(inputs):
    return app.PinsLock.model_validate(inputs)


def locked(value):
    return app.LockedInput.model_validate(value)


def test_renders_updated_inputs_with_compare_links():
    old_revision = "1" * 40
    new_revision = "2" * 40
    unchanged_revision = "3" * 40
    old_lock = lock(
        {
            "nixpkgs": github_lock(old_revision, "NixOS", "nixpkgs"),
            "unchanged": github_lock(unchanged_revision),
        }
    )
    new_lock = lock(
        {
            "nixpkgs": github_lock(new_revision, "NixOS", "nixpkgs"),
            "unchanged": github_lock(unchanged_revision),
        }
    )

    body = app.render_body(old_lock, new_lock, "schedule")

    assert "| Input | Update | Diff |" in body
    assert "| `nixpkgs` | `1111111` → `2222222` |" in body
    assert f"https://github.com/NixOS/nixpkgs/compare/{old_revision}...{new_revision}" in body
    assert "unchanged" not in body
    assert body.endswith("Trigger: schedule\n")


def test_renders_unchanged_pins():
    pins = lock({"nixpkgs": github_lock("a" * 40)})

    body = app.render_body(pins, pins, "schedule")

    assert "No flake input revisions changed." in body
    assert "| Input |" not in body


def test_declared_url_changes_are_not_input_updates():
    pin = github_lock("a" * 40)
    old_lock = lock({"$declared": {"input": "github:example/project/main"}, "input": pin})
    new_lock = lock({"$declared": {"input": "github:example/project/stable"}, "input": pin})

    body = app.render_body(old_lock, new_lock, "schedule")

    assert "No flake input revisions changed." in body
    assert "$declared" not in body


def test_marks_cross_repository_updates_without_compare_link():
    old_lock = lock({"input": github_lock("a" * 40, repo="old")})
    new_lock = lock({"input": github_lock("b" * 40, repo="new")})

    body = app.render_body(old_lock, new_lock, "schedule")

    assert "| `input` | `aaaaaaa` → `bbbbbbb` | Unavailable |" in body


def test_supports_git_urls_for_github_inputs():
    old_revision = "a" * 40
    new_revision = "b" * 40
    old = locked(
        {
            "rev": old_revision,
            "type": "git",
            "url": "https://github.com/example/project.git",
        }
    )
    new = old.model_copy(update={"rev": new_revision})

    assert app.compare_url(old, new) == (
        f"https://github.com/example/project/compare/{old_revision}...{new_revision}"
    )


@pytest.mark.parametrize(
    "release_path",
    [
        "nixos/26.05/nixos-26.05.11829.a033e66ab94a",
        "nixpkgs/26.05-darwin/nixpkgs-darwin-26.05pre1016318.7529d323f8f9",
        "nixpkgs/nixpkgs-26.11pre1092129.319e4cebef10",
    ],
)
def test_renders_channel_tarball_updates_with_compare_links(release_path):
    old_revision = "a" * 40
    new_revision = "b" * 40
    old = {
        "type": "tarball",
        "url": f"https://releases.nixos.org/{release_path}/nixexprs.tar.zst",
        "rev": old_revision,
    }
    new = {**old, "rev": new_revision}

    body = app.render_body(lock({"channel": old}), lock({"channel": new}), "schedule")

    assert "| `channel` | `aaaaaaa` → `bbbbbbb` | [Compare](" in body
    assert f"https://github.com/NixOS/nixpkgs/compare/{old_revision}...{new_revision}" in body


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/nixpkgs/nixexprs.tar.zst",
        "https://releases.nixos.org/other/source.tar.zst",
    ],
)
def test_unrecognized_tarballs_have_no_compare_link(url):
    old = locked({"type": "tarball", "url": url, "rev": "a" * 40})
    new = old.model_copy(update={"rev": "b" * 40})

    assert app.compare_url(old, new) is None


def test_supports_gitlab_compare_links():
    old = locked(
        {
            "owner": "example",
            "repo": "project",
            "rev": "a" * 40,
            "type": "gitlab",
        }
    )
    new = old.model_copy(update={"rev": "b" * 40})

    assert app.compare_url(old, new) == (
        f"https://gitlab.com/example/project/-/compare/{'a' * 40}...{'b' * 40}"
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ({"type": "path", "path": "/src/input"}, "/src/input"),
        ({"type": "tarball", "narHash": "sha256-value"}, "sha256-value"),
        ({"type": "unknown"}, "unknown"),
    ],
)
def test_revision_uses_available_lock_identity(value, expected):
    assert app.revision(locked(value)) == expected


@pytest.mark.parametrize("metadata", [{}, {"$declared": {"nixpkgs": "github:NixOS/nixpkgs"}}])
def test_load_lock_rejects_invalid_pin(tmp_path, metadata):
    lock_path = tmp_path / "pins.lock.json"
    lock_path.write_text(
        json.dumps({**metadata, "nixpkgs": {"rev": "a" * 40}}),
        encoding="utf-8",
    )

    with pytest.raises(app.Error, match="invalid input lock"):
        app.load_lock(lock_path)


@pytest.mark.parametrize("metadata", [{}, {"$declared": {"nixpkgs": "github:NixOS/nixpkgs"}}])
def test_main_writes_summary(tmp_path, metadata):
    old_lock = tmp_path / "old.lock"
    new_lock = tmp_path / "new.lock"
    output = tmp_path / "summary.md"
    old_lock.write_text(
        json.dumps({**metadata, "nixpkgs": github_lock("a" * 40, "NixOS", "nixpkgs")}),
        encoding="utf-8",
    )
    new_lock.write_text(
        json.dumps(
            {
                "$declared": {"nixpkgs": "github:NixOS/nixpkgs"},
                "nixpkgs": github_lock("b" * 40, "NixOS", "nixpkgs"),
            }
        ),
        encoding="utf-8",
    )

    result = app.main(
        [
            str(old_lock),
            str(new_lock),
            "--trigger",
            "schedule",
            "--output",
            str(output),
        ]
    )

    assert result == 0
    body = output.read_text(encoding="utf-8")
    assert "`aaaaaaa` → `bbbbbbb`" in body
    assert "https://github.com/NixOS/nixpkgs/compare/" in body
    assert "$declared" not in body


def test_main_reports_unreadable_lock(tmp_path, capsys):
    with pytest.raises(SystemExit) as raised:
        app.main(
            [
                str(tmp_path / "missing.lock"),
                str(tmp_path / "also-missing.lock"),
                "--trigger",
                "schedule",
                "--output",
                str(tmp_path / "summary.md"),
            ]
        )

    assert raised.value.code == 2
    assert "failed to read" in capsys.readouterr().err


def test_summary_includes_schema_changes_and_literal_patch_failures(tmp_path):
    pins = tmp_path / "pins.json"
    pins.write_text("{}")
    paths = [
        tmp_path / "nixos/_mixins/bazarr/schema.json",
        tmp_path / "nixos/_mixins/servarr/schema/sonarr.json",
        tmp_path / "nixos/_mixins/seerr/schema/settings.json",
    ]
    for path in paths:
        path.parent.mkdir(parents=True)
        path.write_text('{"version":"1"}')
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "nixos"], cwd=tmp_path, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "baseline",
        ],
        cwd=tmp_path,
        check=True,
    )
    paths[0].write_text('{"info":{"version":"2"}}')
    paths[1].write_text('{"version":"1","changed":true}')
    paths[2].write_text("{}")

    report = tmp_path / "report.json"
    error = "hunk #1\n`````\nrun `tack update`"
    report.write_text(
        json.dumps(
            {
                "kind": "tack-update",
                "pins": [
                    {"name": "bad", "status": "failed", "error": error},
                    {"name": "good", "status": "updated", "error": None},
                ],
            }
        )
    )
    output = tmp_path / "summary.md"
    assert (
        app.main(
            [
                str(pins),
                str(pins),
                "--trigger",
                "schedule",
                "--output",
                str(output),
                "--schema",
                str(paths[0]),
                "--schema",
                str(paths[1]),
                "--schema",
                str(paths[2]),
                "--tack-report",
                str(report),
                "--run-url",
                "https://example.org/run",
            ]
        )
        == 0
    )
    body = output.read_text()
    assert "**Updated settings schemas**\n\n- Bazarr 1 → 2\n- Sonarr\n- Seerr\n" in body
    assert f"`bad` stayed pinned.\n\n``````\n{error}\n``````" in body
    assert "[Failed update run](https://example.org/run)" in body
    assert "`good` stayed pinned" not in body


def test_invalid_tack_report_cannot_produce_a_summary(tmp_path):
    pins = tmp_path / "pins.json"
    pins.write_text("{}")
    output = tmp_path / "body"
    with pytest.raises(SystemExit):
        app.main(
            [
                str(pins),
                str(pins),
                "--trigger",
                "schedule",
                "--tack-report",
                str(pins),
                "--run-url",
                "url",
                "--output",
                str(output),
            ]
        )
    assert not output.exists()
