package repairui

import (
	"context"
	"fmt"
	"net/url"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/planning"
)

type listFilter struct {
	Service jobs.Service
	State   string
	Query   string
	View    string
}

func readListFilter(query url.Values) listFilter {
	return listFilter{
		Service: jobs.Service(query.Get("service")), State: query.Get("state"),
		Query: strings.TrimSpace(query.Get("q")), View: query.Get("view"),
	}
}

func (filter listFilter) validate() error {
	if filter.Service != "" && filter.Service != jobs.Radarr && filter.Service != jobs.Lidarr {
		return fmt.Errorf("unknown service %q", filter.Service)
	}
	switch filter.View {
	case "", "inbox", "activity", "history":
		return nil
	default:
		return fmt.Errorf("unknown view %q", filter.View)
	}
}

type jobListing struct {
	Items         []item
	InputCount    int
	ReviewCount   int
	ActivityCount int
}

// Count all current jobs in the chosen service before narrowing the list.
// The inbox and activity links show those totals even during a search.
func (app *Handler) filteredJobs(ctx context.Context, filter listFilter) (jobListing, error) {
	var list jobListing
	for _, service := range []jobs.Service{jobs.Lidarr, jobs.Radarr} {
		if filter.Service != "" && service != filter.Service {
			continue
		}
		records, err := app.config.Store.List(ctx, service)
		if err != nil {
			return jobListing{}, err
		}
		for _, job := range records {
			entry := present(job)
			history := (!job.InQueue && job.Outcome != jobs.OutcomeBlocklistUnconfirmed) ||
				job.State == jobs.Removed || job.State == jobs.Imported
			inbox := !history && needsReview(entry)
			if !history {
				list.ActivityCount++
			}
			if inbox {
				entry.InboxGroup = inboxGroup(entry)
				if entry.InboxGroup == "input" {
					list.InputCount++
				} else {
					list.ReviewCount++
				}
			}
			if filter.matches(entry, history, inbox) {
				list.Items = append(list.Items, entry)
			}
		}
	}
	return list, nil
}

func inboxGroup(entry item) string {
	// Retry buttons use the question API but need no new information.
	if entry.Job.PendingAction == jobs.ConfirmRemoval {
		return "input"
	}
	if entry.Attention != nil {
		if entry.Attention.Kind == planning.Retry {
			return "technical"
		}
		return "input"
	}
	if entry.Job.InspectionProblem() != "" || entry.Job.State == jobs.Failed {
		return "technical"
	}
	switch entry.Outcome {
	case "incomplete_release", "unsupported_repair", "unsafe_to_repair", "replacement_blocked":
		return string(entry.Outcome)
	case jobs.OutcomePlannerFailed, jobs.OutcomeInterrupted:
		return "technical"
	default:
		return "other"
	}
}

func needsReview(entry item) bool {
	job := entry.Job
	if job.PendingAction == jobs.ConfirmRemoval {
		return true
	}
	if job.PendingAction != "" && !(job.PendingAction == jobs.Reconsider && job.InspectionProblem() != "") {
		return false
	}
	if entry.Outcome == jobs.OutcomeIncompleteDownload {
		return false
	}
	if entry.Outcome == "no_repair_needed" {
		return false
	}
	if entry.Outcome == jobs.OutcomeQueueNotReady && len(job.Findings) == 1 && job.Findings[0] == "unsupported_queue_state" {
		return false
	}
	// A technical stop still needs a decision even when the collector or
	// planner cannot offer a question. Keep it visible alongside retries.
	return entry.Attention != nil || job.State == jobs.Blocked || job.State == jobs.Failed || job.CollectionError != "" || len(job.Findings) > 0
}

func (filter listFilter) matches(entry item, history, inbox bool) bool {
	switch {
	case filter.View == "inbox" && !inbox:
		return false
	case filter.View == "activity" && history:
		return false
	case filter.View == "history" && !history:
		return false
	}
	if filter.State != "" && string(entry.Job.State) != filter.State {
		return false
	}
	if filter.Query == "" {
		return true
	}
	searchable := strings.Join([]string{
		entry.Subject, entry.Job.Title, entry.Status, entry.Explanation, entry.Job.Reason, entry.Job.InspectionProblem(),
	}, " ")
	return strings.Contains(strings.ToLower(searchable), strings.ToLower(filter.Query))
}
