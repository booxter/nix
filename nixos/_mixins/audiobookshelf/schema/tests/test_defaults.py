import os
from pathlib import Path

import pytest
from audiobookshelf_defaults import extract, parse


def test_writable_settings() -> None:
    settings = extract(Path(os.environ["SERVER"]))
    assert "scannerFindCovers" in settings["server"]
    assert "tokenSecret" not in settings["server"]
    assert "authOpenIDIssuerURL" in settings["oidc"]
    assert "authOpenIDSamplePermissions" not in settings["oidc"]
    assert "epubsAllowScriptedContent" in settings["library"]
    assert "podcastSearchRegion" not in settings["library"]


def test_invalid_source(tmp_path: Path) -> None:
    path = tmp_path / "broken.js"
    path.write_text("class Broken {")
    with pytest.raises(ValueError, match="Cannot parse"):
        parse(path)
