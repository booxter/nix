package contracts

type RepairCaseV3 = RadarrRepairCaseVersion3
type DVDOverlap = OverlapElement
type DVDOverlapRange = RangeElement

// A case has at most one grab. Its reference stays local to the case so a
// repeated grab of the same release cannot change the case or plan identity.
func NewGrab(title string, quality *string, languages []string) *Grab {
	if len(languages) == 0 {
		languages = nil
	}
	return &Grab{
		EvidenceID: "evidence:grab", SourceTitle: title,
		Quality: quality, Languages: languages,
	}
}

type DecisionAction string

const (
	CapabilityActionJoinParts        CapabilityAction = "join_parts_v1"
	CapabilityActionManualImportFile CapabilityAction = "manual_import_file_v1"
	CapabilityActionRemuxBluray      CapabilityAction = "remux_bluray_v1"
	CapabilityActionRemuxDVD         CapabilityAction = "remux_dvd_v2"

	ActionNoRepair         DecisionAction = "no_repair"
	ActionJoinParts        DecisionAction = "join_parts_v1"
	ActionManualImportFile DecisionAction = "manual_import_file_v1"
	ActionRemuxBluray      DecisionAction = "remux_bluray_v1"
	ActionRemuxDVD         DecisionAction = "remux_dvd_v2"
)

type RepairDecisionV3 struct {
	Kind             DecisionAction
	NoRepair         *NoRepairDecision
	JoinParts        *JoinDecision
	ManualImportFile *ManualImportFileDecision
	RemuxBluray      *RemuxBlurayDecision
	RemuxDVD         *RemuxDVDDecision
}

func (decision RepairDecisionV3) CaseID() string {
	switch decision.Kind {
	case ActionNoRepair:
		if decision.NoRepair != nil {
			return decision.NoRepair.CaseID
		}
	case ActionJoinParts:
		if decision.JoinParts != nil {
			return decision.JoinParts.CaseID
		}
	case ActionManualImportFile:
		if decision.ManualImportFile != nil {
			return decision.ManualImportFile.CaseID
		}
	case ActionRemuxBluray:
		if decision.RemuxBluray != nil {
			return decision.RemuxBluray.CaseID
		}
	case ActionRemuxDVD:
		if decision.RemuxDVD != nil {
			return decision.RemuxDVD.CaseID
		}
	}
	return ""
}
