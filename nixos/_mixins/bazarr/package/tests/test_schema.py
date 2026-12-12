import json

import pytest
from bazarr_config.schema import extract, main


def test_generate(tmp_path, capsys):
    source = tmp_path / "config.py"
    source.write_text('Validator("sonarr.port", is_type_of=int)')
    main([str(source), "1"])
    schema = json.loads(capsys.readouterr().out)
    assert schema["properties"]["sonarr"]["properties"]["port"] == {"type": "integer"}


def test_validator_schema() -> None:
    schema = extract(
        """
Validator("general.minimum_score", is_type_of=int, gte=0, lte=100)
Validator("general.path_mappings", is_type_of=list)
Validator("general.serie_default_profile", is_type_of=(int, str))
Validator("general.theme", is_type_of=str, is_in=["dark", "light"])
Validator("general.schedule", is_type_of=int, is_in=[60, NEVER])
Validator("general.unsupported", is_type_of=dict)
Validator("auth.apikey", is_type_of=str)
Validator("sonarr.apikey", is_type_of=str)
""",
        "1",
    )
    assert schema["secrets"] == ["sonarr.apikey"]
    assert schema["properties"] == {
        "general": {
            "type": "object",
            "properties": {
                "minimum_score": {"type": "integer", "minimum": 0, "maximum": 100},
                "path_mappings": {
                    "type": "array",
                    "items": {"type": "array", "items": {"type": "string"}},
                },
                "serie_default_profile": {"type": "integer"},
                "theme": {"type": "string", "enum": ["dark", "light"]},
                "schedule": {"type": "integer"},
            },
        }
    }
    with pytest.raises(ValueError):
        extract("", "1")
