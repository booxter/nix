package repairui

import (
	"encoding/json"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/planning"
)

func reviewFor(job jobs.Job) review {
	var plan decision
	_ = json.Unmarshal(job.Plan, &plan)
	outcome := classifyOutcome(job, plan)
	question := attentionFor(job, outcome)
	if outcome == jobs.OutcomeBlocklistUnconfirmed {
		return review{Outcome: outcome, Actions: availableActions{"dismiss": true}}
	}
	canAct := job.AcceptsActions()
	return review{
		Decision: plan, Outcome: outcome, Attention: question,
		Actions: availableActions{
			"answer":     question != nil,
			"remove":     canAct,
			"reconsider": canAct && question == nil && job.State != jobs.Imported,
		},
	}
}

func attentionFor(job jobs.Job, outcome jobs.Outcome) *planning.Question {
	if !job.InQueue || job.PendingAction != "" || job.CollectionError != "" || len(job.Findings) > 0 ||
		(job.State != jobs.Blocked && job.State != jobs.Failed) {
		return nil
	}
	if job.AttemptQuestion != nil {
		return job.AttemptQuestion
	}
	if outcome == jobs.OutcomeEvidenceChanged ||
		outcome == jobs.OutcomeAlreadyReviewed && job.PlanResult != nil && job.PlanResult.Outcome == planning.Repair {
		return planning.RetryPlanning()
	}
	if job.PlanResult != nil {
		return job.PlanResult.Question
	}
	return nil
}
