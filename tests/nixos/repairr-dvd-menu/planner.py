"""Exercise the production planner with a deterministic model at its normal boundary."""

import asyncio
import json
import re
from pathlib import Path

from media_repair_planner.server_cli import main
from media_repair_planner.structured_model import StructuredModelResponse


class MenuModel:
    async def decide_json(
        self, system_instruction, case_content, decision_model, case_id, correction=()
    ):
        del system_instruction, decision_model, case_id, correction
        case = json.loads(case_content)
        await asyncio.to_thread(Path("/var/lib/repairr/model-case.json").write_text, case_content)
        parts = {}
        for capability in case["capabilities"]:
            for button in capability.get("menu_buttons", []):
                match = re.search(r"\b([12])\.\s*d[ií]l\b", button["label"], re.IGNORECASE)
                if match:
                    parts[int(match[1])] = capability["capability_id"]
        decision = {
            "schema_version": case["schema_version"],
            "case_id": case["case_id"],
            "evidence_refs": list(parts.values()),
        }
        if set(parts) == {1, 2}:
            decision.update(
                action="remux_dvd_v2",
                ordered_title_ids=[parts[1], parts[2]],
                explanation="The Czech DVD menu labels establish part 1 followed by part 2.",
            )
        else:
            decision.update(
                action="no_repair",
                reason="ambiguous_part_order",
                explanation="Menu labels are missing; title numbers do not establish order.",
                missing_evidence=["part_order"],
            )
        return StructuredModelResponse(json.dumps(decision), "DVD menu fixture")


raise SystemExit(main(model_factory=lambda settings, usage: MenuModel()))
