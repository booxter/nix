from __future__ import annotations

import json

import httpx
import pytest
from media_repair_planner.api import (
    ContractEndpoint,
    create_app,
)
from media_repair_planner.case_models import RepairCaseV3
from media_repair_planner.decision_models import RepairDecisionV3
from media_repair_planner.decision_validation_core import DecisionViolation, ViolationCode
from media_repair_planner.lidarr_case_models import LidarrRepairCaseV3
from media_repair_planner.lidarr_contracts import (
    ContractError,
    decode_case,
    decode_decision,
    encode_decision,
)
from media_repair_planner.lidarr_decision_models import LidarrRepairDecisionV3
from media_repair_planner.lidarr_planning import LidarrPlanner
from media_repair_planner.lidarr_validation import (
    validate_decision_for_case,
    validate_decision_object,
)
from media_repair_planner.planning_core import PlanningContext
from media_repair_planner.structured_model import StructuredModelResponse
from pydantic import BaseModel

CASE_ID = "sha256:" + "a" * 64


def case_value() -> dict[str, object]:
    artifacts = []
    assessments = []
    tracks = []
    for number, title in ((1, "First"), (2, "Second")):
        artifact_id = f"artifact:{number}"
        artifacts.append(
            {
                "artifact_id": artifact_id,
                "relative_path": f"{number:02d} - {title}.flac",
                "fingerprint": "sha256:" + str(number) * 64,
                "size_bytes": 1000 * number,
                "duration_ms": 180000 + number,
                "formats": ["flac"],
                "tags": [
                    {"name": "artist", "value": "Artist"},
                    {"name": "album", "value": "Album"},
                    {"name": "title", "value": title},
                    {"name": "track", "value": str(number)},
                ],
                "streams": [
                    {
                        "kind": "audio",
                        "codec": "flac",
                        "sample_rate_hz": 44100,
                        "channels": 2,
                        "bit_rate_bps": None,
                    }
                ],
            }
        )
        assessments.append(
            {
                "artifact_id": artifact_id,
                "album_id": 3,
                "release_id": 4,
                "track_ids": [number + 4],
                "tag_title": title,
                "tag_artist": "Artist",
                "tag_album": "Album",
                "tag_track_numbers": [number],
                "rejections": [],
            }
        )
        tracks.append(
            {
                "track_id": number + 4,
                "release_id": 4,
                "number": str(number),
                "absolute_number": number,
                "medium_number": 1,
                "title": title,
                "duration_ms": 180000 + number,
                "has_file": False,
            }
        )
    return {
        "schema_version": "lidarr-repair/v3",
        "case_id": CASE_ID,
        "observed_at": "2026-09-21T12:00:00Z",
        "queue": {
            "queue_id": 1,
            "title": "Artist - Album",
            "download_ref": "download:one",
            "messages": ["Found archive file, might need to be extracted"],
        },
        "album": {
            "album_id": 3,
            "artist_id": 2,
            "artist": "Artist",
            "title": "Album",
            "monitored": True,
        },
        "releases": [
            {
                "release_id": 4,
                "foreign_release_id": "release",
                "title": "Album",
                "disambiguation": "",
                "format": "Album",
                "countries": [],
                "labels": [],
                "track_count": 2,
                "medium_count": 1,
                "monitored": True,
            }
        ],
        "tracks": tracks,
        "artifacts": artifacts,
        "assessments": assessments,
        "capabilities": [
            {
                "action": "import_missing_tracks_v1",
                "capability_id": "capability:one",
                "album_id": 3,
                "artifact_ids": ["artifact:1", "artifact:2"],
                "release_id": 4,
                "track_ids": [5, 6],
            }
        ],
    }


def decision_value(**changes: object) -> dict[str, object]:
    value: dict[str, object] = {
        "schema_version": "lidarr-repair/v3",
        "case_id": CASE_ID,
        "action": "import_missing_tracks_v1",
        "capability_id": "capability:one",
        "album_id": 3,
        "release_id": 4,
        "mappings": [
            {"artifact_id": "artifact:1", "track_id": 5},
            {"artifact_id": "artifact:2", "track_id": 6},
        ],
        "evidence_refs": ["artifact:1", "artifact:2"],
        "explanation": "Tags, numbering, and durations agree with the complete release.",
    }
    value.update(changes)
    return value


def test_album_grab_can_only_be_cited_when_present() -> None:
    case = case_value()
    data = decision_value(evidence_refs=["evidence:grab"])
    decision = decode_decision(json.dumps(data).encode())
    violations = validate_decision_for_case(decode_case(json.dumps(case).encode()), decision)
    assert violations[0].code == ViolationCode.UNKNOWN_EVIDENCE

    case["grab"] = {
        "evidence_id": "evidence:grab",
        "source_title": "Artist - Album [CD]",
        "quality": "FLAC",
    }
    assert validate_decision_for_case(decode_case(json.dumps(case).encode()), decision) == ()


def repair_case() -> LidarrRepairCaseV3:
    return decode_case(json.dumps(case_value()).encode())


def repair_decision(**changes: object) -> LidarrRepairDecisionV3:
    return decode_decision(json.dumps(decision_value(**changes)).encode())


def model_decision_value(**changes: object) -> dict[str, object]:
    return decision_value(capability_id="capability:1", **changes)


class ScriptedModel:
    def __init__(self, outputs: list[str | Exception]) -> None:
        self.outputs = outputs
        self.calls: list[tuple[str, str, str, tuple[DecisionViolation, ...]]] = []

    async def decide_json(
        self,
        system_instruction: str,
        case_content: str,
        decision_model: type[BaseModel],
        case_id: str,
        correction: tuple[DecisionViolation, ...] = (),
    ) -> StructuredModelResponse:
        assert decision_model is LidarrRepairDecisionV3
        self.calls.append((system_instruction, case_content, case_id, correction))
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        return StructuredModelResponse(output, "Scripted")


async def test_lidarr_planner_returns_complete_mapping() -> None:
    expected = repair_decision()
    model = ScriptedModel([json.dumps(model_decision_value())])
    case = repair_case()

    decision = await LidarrPlanner(model).plan(case)

    assert decision == expected
    assert len(model.calls) == 1
    assert model.calls[0][2] == CASE_ID


async def test_lidarr_planner_returns_partial_mapping() -> None:
    expected = repair_decision(
        mappings=[{"artifact_id": "artifact:1", "track_id": 5}],
        evidence_refs=["artifact:1"],
    )
    model = ScriptedModel(
        [
            json.dumps(
                model_decision_value(
                    mappings=[{"artifact_id": "artifact:1", "track_id": 5}],
                    evidence_refs=["artifact:1"],
                )
            )
        ]
    )

    decision = await LidarrPlanner(model).plan(repair_case())

    assert decision == expected
    assert len(model.calls) == 1


async def test_lidarr_planner_corrects_invalid_mapping_then_falls_back() -> None:
    invalid = json.dumps(
        model_decision_value(
            mappings=[
                {"artifact_id": "artifact:1", "track_id": 5},
                {"artifact_id": "artifact:1", "track_id": 5},
            ]
        )
    )
    model = ScriptedModel([invalid, invalid])

    decision = await LidarrPlanner(model).plan(repair_case())

    assert decision.root.action == "no_repair"
    assert decision.root.case_id.root == CASE_ID
    assert len(model.calls) == 2
    assert len(model.calls[1][3]) == 2
    assert all(item.code == ViolationCode.INVALID_FIELD for item in model.calls[1][3])


async def test_lidarr_planner_logs_bounded_fallback_evidence(
    caplog: pytest.LogCaptureFixture,
) -> None:
    invalid = json.dumps(
        model_decision_value(
            mappings=[
                {"artifact_id": "artifact:1", "track_id": 5},
                {"artifact_id": "artifact:1", "track_id": 5},
            ]
        )
    )
    model = ScriptedModel([invalid, invalid])

    decision = await LidarrPlanner(model).plan(repair_case())

    assert decision.root.action == "no_repair"
    assert len(caplog.records) == 1
    assert caplog.records[0].levelname == "WARNING"
    assert (
        caplog.records[0]
        .getMessage()
        .startswith(f"planner used fallback case_id={CASE_ID} attempts=2 errors=")
    )
    assert (
        "decision field does not satisfy the schema at mappings.artifact_id"
        in caplog.records[0].getMessage()
    )


async def test_lidarr_planner_corrects_malformed_output() -> None:
    model = ScriptedModel(["not JSON", json.dumps(model_decision_value())])

    decision = await LidarrPlanner(model).plan(repair_case())

    assert decision == repair_decision()
    assert len(model.calls) == 2
    assert model.calls[1][3][0].code == ViolationCode.INVALID_JSON


def test_lidarr_semantic_validation_rejects_unoffered_values() -> None:
    decision = repair_decision(
        case_id="sha256:" + "b" * 64,
        capability_id="capability:other",
        evidence_refs=["artifact:other"],
    )

    violations = validate_decision_for_case(repair_case(), decision)

    assert [item.code for item in violations] == [
        ViolationCode.CASE_ID_MISMATCH,
        ViolationCode.UNKNOWN_EVIDENCE,
        ViolationCode.UNKNOWN_CAPABILITY,
    ]


def test_lidarr_semantic_validation_rejects_album_and_release() -> None:
    decision = repair_decision(album_id=9, release_id=10)

    violations = validate_decision_for_case(repair_case(), decision)

    assert [item.path for item in violations] == [("album_id",), ("release_id",)]


def test_lidarr_semantic_validation_allows_unused_existing_track_artifact() -> None:
    value = case_value()
    tracks = value["tracks"]
    assert isinstance(tracks, list)
    assert isinstance(tracks[0], dict)
    tracks[0]["has_file"] = True
    capabilities = value["capabilities"]
    assert isinstance(capabilities, list)
    assert isinstance(capabilities[0], dict)
    capabilities[0]["track_ids"] = [6]
    repair_case = decode_case(json.dumps(value).encode())
    decision = repair_decision(
        mappings=[{"artifact_id": "artifact:2", "track_id": 6}],
    )

    assert validate_decision_for_case(repair_case, decision) == ()


def test_lidarr_semantic_validation_allows_partial_mapping() -> None:
    decision = repair_decision(
        mappings=[{"artifact_id": "artifact:1", "track_id": 5}],
        evidence_refs=["artifact:1"],
    )

    assert validate_decision_for_case(repair_case(), decision) == ()


def test_lidarr_no_repair_is_valid() -> None:
    decision = decode_decision(
        json.dumps(
            {
                "schema_version": "lidarr-repair/v3",
                "case_id": CASE_ID,
                "action": "no_repair",
                "reason": "ambiguous_tracks",
                "evidence_refs": ["artifact:1"],
                "explanation": "The two track mappings remain ambiguous.",
            }
        ).encode()
    )

    assert validate_decision_for_case(repair_case(), decision) == ()


def test_lidarr_contract_rejects_unknown_fields() -> None:
    value = case_value()
    value["private"] = "not allowed"
    try:
        decode_case(json.dumps(value).encode())
    except ContractError as error:
        assert "contract validation failed" in str(error)
    else:
        raise AssertionError("invalid contract was accepted")


def test_lidarr_object_validation_explains_missing_and_unknown_action() -> None:
    missing = validate_decision_object({})
    unknown = validate_decision_object({"action": "run_command"})

    assert missing[0].code == ViolationCode.MISSING_FIELD
    assert unknown[0].allowed_values == ("no_repair", "import_missing_tracks_v1")


class NeverRadarrPlanner:
    async def plan(
        self, repair_case: RepairCaseV3, context: PlanningContext | None = None
    ) -> RepairDecisionV3:
        raise AssertionError("wrong endpoint")


class StaticLidarrPlanner:
    def __init__(self) -> None:
        self.contexts: list[PlanningContext | None] = []

    async def plan(
        self, repair_case: LidarrRepairCaseV3, context: PlanningContext | None = None
    ) -> LidarrRepairDecisionV3:
        assert repair_case.case_id.root == CASE_ID
        self.contexts.append(context)
        return repair_decision()


@pytest.mark.parametrize("include_prior", [False, True])
async def test_lidarr_planning_with_guidance(include_prior: bool) -> None:
    planner = StaticLidarrPlanner()
    endpoint = ContractEndpoint(
        planner=planner,
        decode_case=decode_case,
        decode_decision=decode_decision,
        encode_decision=encode_decision,
        case_id=lambda repair_case: repair_case.case_id.root,
        decision_case_id=lambda decision: decision.root.case_id.root,
    )
    app = create_app(
        NeverRadarrPlanner(),
        additional_endpoints={"/lidarr/plan": endpoint},
    )
    guidance = "Check the disc and absolute track numbering."
    payload = {
        "repair_case": case_value(),
        "operator_guidance": guidance,
        "selected_release_id": 4,
    }
    if include_prior:
        payload["prior_decision"] = decision_value()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://planner") as client:
        response = await client.post("/lidarr/plan", json=payload)

    assert response.status_code == 200
    assert decode_decision(response.content) == repair_decision()
    context = planner.contexts[0]
    assert context is not None
    content = context.user_content
    assert content["prior_decision"] == payload.get("prior_decision")
    assert content["selected_release_id"] == 4
    assert content["operator_guidance"] == {
        "text": guidance,
        "authority": "policy_override",
        "media_evidence": False,
    }
