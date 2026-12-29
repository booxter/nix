package repairui

import (
	"testing"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/planning"
)

func TestReviewUsesTheSavedQuestion(t *testing.T) {
	job := jobs.Job{
		State: jobs.Blocked, InQueue: true,
		PlanResult:      &planning.Result{Outcome: planning.AskOperator, Question: planning.RetryPlanning()},
		AttemptQuestion: planning.ResumeRepair(),
	}
	if got := reviewFor(job); got.Attention == nil || got.Attention.Title != "Resume interrupted repair" || !got.Actions["answer"] {
		t.Fatalf("attempt question lost: %+v", got)
	}

	job.AttemptQuestion = nil
	job.PlanResult = &planning.Result{Outcome: planning.Repair}
	job.Outcome = jobs.OutcomeAlreadyReviewed
	if got := reviewFor(job); got.Attention == nil || got.Attention.Kind != planning.Retry {
		t.Fatalf("restored repair should offer a retry: %+v", got)
	}
}
