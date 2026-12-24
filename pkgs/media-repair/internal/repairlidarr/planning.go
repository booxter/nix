package repairlidarr

import (
	"context"
	"encoding/json"
	"slices"
	"sort"

	"github.com/booxter/nix-config/media-repair/contracts"
	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/lidarrrepair"
	"github.com/booxter/nix-config/media-repair/internal/planning"
	"github.com/booxter/nix-config/media-repair/internal/repair"
	"github.com/booxter/nix-config/media-repair/lidarrcontracts"
)

type planningInputs struct {
	Grab      *contracts.Grab            `json:"grab,omitempty"`
	Album     lidarrcontracts.Album      `json:"album"`
	Releases  []lidarrcontracts.Release  `json:"releases"`
	Tracks    []lidarrcontracts.Track    `json:"tracks"`
	Artifacts []lidarrcontracts.Artifact `json:"artifacts"`
	Upgrades  []int64                    `json:"upgrades,omitempty"`
}

func planningCaseInputs(repairCase lidarrcontracts.Case) planningInputs {
	inputs := planningInputs{
		Grab:  repairCase.Grab,
		Album: repairCase.Album, Releases: slices.Clone(repairCase.Releases),
		Tracks: slices.Clone(repairCase.Tracks), Artifacts: slices.Clone(repairCase.Artifacts),
	}
	// Missing tracks are already implicit in the catalog. An existing
	// track can become eligible without any change to HasFile.
	existing := make(map[int64]bool)
	for _, track := range inputs.Tracks {
		existing[track.TrackID] = track.HasFile
	}
	for _, offer := range repairCase.Capabilities {
		for _, id := range offer.TrackIDs {
			if existing[id] {
				inputs.Upgrades = append(inputs.Upgrades, id)
			}
		}
	}
	slices.Sort(inputs.Upgrades)

	sort.Slice(inputs.Releases, func(i, j int) bool { return inputs.Releases[i].ReleaseID < inputs.Releases[j].ReleaseID })
	sort.Slice(inputs.Tracks, func(i, j int) bool { return inputs.Tracks[i].TrackID < inputs.Tracks[j].TrackID })
	sort.Slice(inputs.Artifacts, func(i, j int) bool { return inputs.Artifacts[i].ArtifactID < inputs.Artifacts[j].ArtifactID })
	return inputs
}

func readPlanningCase(data json.RawMessage) (lidarrcontracts.Case, error) {
	var record lidarrrepair.Record
	if err := json.Unmarshal(data, &record); err != nil {
		return lidarrcontracts.Case{}, err
	}
	return record.PlanningCase()
}

func (adapter *Adapter) PlanningInputs(data json.RawMessage) (planning.Inputs, error) {
	repairCase, err := readPlanningCase(data)
	if err != nil {
		return planning.Inputs{}, err
	}
	return planning.NewInputs(planningCaseInputs(repairCase))
}

func (adapter *Adapter) Plan(ctx context.Context, job jobs.Job) (repair.Decision, error) {
	repairCase, err := readPlanningCase(job.Evidence)
	if err != nil {
		return repair.Decision{}, err
	}

	if len(repairCase.Artifacts) == 0 {
		return repair.PlannerStop(nil, "incomplete_release",
			"All supplied tracks were imported. The album still needs tracks from another download.", nil), nil
	}

	decision, err := adapter.Planner.PlanLidarr(ctx, repairCase, repair.Guidance(job))
	if err != nil {
		return repair.Decision{}, err
	}

	if err := lidarrrepair.ValidateDecision(repairCase, decision); err != nil {
		return repair.Decision{}, err
	}

	data, err := lidarrcontracts.EncodeDecision(decision)
	if stop := decision.NoRepair; stop != nil {
		question := Question(repairCase, stop.Reason)
		return repair.PlannerStop(data, stop.Reason, stop.Explanation, question), err
	}
	return repair.Decision{Data: data, Result: planning.Result{Outcome: planning.Repair}}, err
}
