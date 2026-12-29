package repairui

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/planning"
)

const releaseEvidence = `{"case":{"releases":[{"release_id":12,"title":"Album","format":"CD","labels":["Label"]}],"capabilities":[{"action":"import_missing_tracks_v1","capability_id":"cap","release_id":12}]}}`

func testInputs(_ jobs.Service, evidence json.RawMessage) (planning.Inputs, error) {
	return planning.NewInputs(struct {
		Evidence json.RawMessage `json:"evidence"`
	}{Evidence: evidence})
}

func addInboxJob(t *testing.T, fixture *fixture, id int64, title string, state jobs.State, reason string, inspection jobs.Outcome) jobs.Job {
	t.Helper()
	job, err := fixture.store.Observe(context.Background(), jobs.Job{
		Service: jobs.Lidarr, QueueID: id, Title: title, SourceFingerprint: "case-a",
		Evidence: json.RawMessage(releaseEvidence), CollectionError: string(inspection), CollectionOutcome: inspection,
	})
	if err != nil {
		t.Fatal(err)
	}
	job.State = state
	result := planning.Result{Outcome: planning.Decline}
	if reason == "ambiguous_release" {
		result = planning.Result{Outcome: planning.AskOperator, Question: &planning.Question{
			Kind: planning.ChooseRelease, Title: "Choose a release", Text: "Which edition should be imported?",
			Button: "Use this release", Choices: []planning.Choice{{Value: "12", Label: "CD (Label)"}},
		}}
	}
	job.PlanResult = &result
	job.Plan, err = json.Marshal(decision{Action: "no_repair", Reason: reason, Explanation: "The edition is uncertain."})
	if err != nil {
		t.Fatal(err)
	}
	if err := fixture.store.FinishPlanning(context.Background(), job); err != nil {
		t.Fatal(err)
	}
	return job
}

func TestInboxIncludesTechnicalStopsAndDeclinedRepairs(t *testing.T) {
	fixture := newFixture(t)
	addInboxJob(t, fixture, 100, "Choose my release", jobs.Blocked, "ambiguous_release", "")
	addInboxJob(t, fixture, 101, "Incomplete download", jobs.Blocked, "ambiguous_release", "incomplete_download")
	addInboxJob(t, fixture, 102, "Technical problem", jobs.Blocked, "ambiguous_release", "invalid_cue_sheet")
	addInboxJob(t, fixture, 103, "Missing audio", jobs.Blocked, "incomplete_release", "")
	addInboxJob(t, fixture, 104, "Already processing", jobs.Ready, "ambiguous_release", "")
	pending := addInboxJob(t, fixture, 105, "Already answered", jobs.Blocked, "ambiguous_release", "")
	if err := fixture.store.RequestReconsideration(context.Background(), pending, planning.Answer{Guidance: "use CD"}, time.Now()); err != nil {
		t.Fatal(err)
	}
	addInboxJob(t, fixture, 106, "Already complete", jobs.Blocked, "no_repair_needed", "")
	stalled := addInboxJob(t, fixture, 107, "Inspection failed", jobs.Blocked, "", jobs.OutcomeOther)
	if err := fixture.store.RequestReconsideration(context.Background(), stalled, planning.Answer{Guidance: "retry"}, time.Now()); err != nil {
		t.Fatal(err)
	}
	inbox := fixture.listJobs(t, "view=inbox")
	if len(inbox) != 4 || inbox[0].Title != "Choose my release" ||
		inbox[1].Title != "Technical problem" || inbox[2].Title != "Missing audio" ||
		inbox[3].Title != "Inspection failed" {
		t.Fatalf("unexpected inbox: %+v", inbox)
	}
	titles := map[string]bool{}
	for _, job := range fixture.listJobs(t, "view=activity") {
		titles[job.Title] = true
	}
	for _, title := range []string{"Incomplete download", "Technical problem", "Missing audio", "Already processing", "Already answered", "Already complete"} {
		if !titles[title] {
			t.Errorf("activity lost %q", title)
		}
	}
}

func TestInboxSeparatesQuestionsFromReview(t *testing.T) {
	fixture := newFixture(t)
	addInboxJob(t, fixture, 100, "Edition", jobs.Blocked, "ambiguous_release", "")
	addInboxJob(t, fixture, 101, "Bad cue", jobs.Blocked, "ambiguous_release", "invalid_cue_sheet")
	addInboxJob(t, fixture, 102, "Missing song", jobs.Blocked, "incomplete_release", "")
	addInboxJob(t, fixture, 103, "Wrong album", jobs.Blocked, "unsafe_to_repair", "")
	addInboxJob(t, fixture, 104, "Whole LP", jobs.Blocked, "unsupported_repair", "")
	retry := addInboxJob(t, fixture, 105, "Changed", jobs.Blocked, "", "")
	retry.Outcome = jobs.OutcomeEvidenceChanged
	if err := fixture.store.FinishPlanning(t.Context(), retry); err != nil {
		t.Fatal(err)
	}

	response := fixture.get("/api/jobs?view=inbox")
	var rows []struct {
		Title      string
		InboxGroup string
		Actions    availableActions
	}
	if err := json.Unmarshal(response.Body.Bytes(), &rows); err != nil {
		t.Fatal(err)
	}
	want := map[string]string{
		"Edition": "input", "Bad cue": "technical", "Changed": "technical",
		"Missing song": "incomplete_release", "Wrong album": "unsafe_to_repair", "Whole LP": "unsupported_repair",
	}
	for _, row := range rows {
		if row.InboxGroup == "" || row.InboxGroup != want[row.Title] {
			t.Fatalf("unexpected inbox group: %+v", row)
		}
		delete(want, row.Title)
		answer := row.Title == "Edition" || row.Title == "Changed"
		if !row.Actions["remove"] || row.Actions["answer"] != answer || row.Actions["reconsider"] == answer {
			t.Fatalf("unexpected actions: %+v", row)
		}
	}
	if len(want) != 0 {
		t.Fatalf("missing jobs: %v", want)
	}

	for _, query := range []string{"view=inbox&q=Missing", "view=activity&state=ready", "view=history"} {
		headers := fixture.get("/api/jobs?" + query).Header()
		if headers.Get("X-Input-Count") != "1" || headers.Get("X-Review-Count") != "5" || headers.Get("X-Inbox-Count") != "6" {
			t.Fatalf("incorrect inbox counts for %s: %v", query, headers)
		}
	}
}

func TestInboxIncludesMissingDownloadsButWaitsForQueueProgress(t *testing.T) {
	for _, scenario := range []struct {
		findings []string
		outcome  jobs.Outcome
		count    int
	}{
		{[]string{"incomplete_download", "unsupported_queue_state"}, jobs.OutcomeIncompleteDownload, 0},
		{[]string{"unsupported_queue_state"}, jobs.OutcomeQueueNotReady, 0},
		{[]string{"download_not_found"}, jobs.OutcomeQueueNotReady, 1},
		{[]string{"unsupported_download_source"}, jobs.OutcomeQueueNotReady, 1},
	} {
		t.Run(scenario.findings[0], func(t *testing.T) {
			fixture := newFixture(t)
			_, err := fixture.store.Observe(context.Background(), jobs.Job{
				Service: jobs.Radarr, QueueID: 100, Title: "Movie",
				Findings: scenario.findings, CollectionOutcome: scenario.outcome,
			})
			if err != nil {
				t.Fatal(err)
			}
			inbox := fixture.listJobs(t, "view=inbox&service=radarr")
			if len(inbox) != scenario.count {
				t.Fatalf("inbox = %+v, want %d items", inbox, scenario.count)
			}
		})
	}
}

func (fixture *fixture) actionRequest(t *testing.T, jobID int64, action string, input actionRequest) *http.Request {
	t.Helper()
	path := fmt.Sprintf("/api/jobs/%d", jobID)
	response := fixture.get(path)
	var current jobResponse
	if err := json.Unmarshal(response.Body.Bytes(), &current); err != nil || !current.Actions[action] {
		t.Fatalf("job does not offer %s: %d %s", action, response.Code, response.Body)
	}
	input.Revision, input.Fingerprint = &current.Revision, &current.Fingerprint
	body, err := json.Marshal(input)
	if err != nil {
		t.Fatal(err)
	}

	request := httptest.NewRequest(http.MethodPost, path+"/"+action, bytes.NewReader(body))
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("Origin", "https://repairr.home.arpa")
	request.Header.Set("X-CSRF-Token", current.CSRFToken)
	for _, cookie := range response.Result().Cookies() {
		request.AddCookie(cookie)
	}
	return request
}

func TestAnswerQueuesOneReviewAndLeavesInbox(t *testing.T) {
	fixture := newFixture(t)
	job := addInboxJob(t, fixture, 100, "Choose my release", jobs.Blocked, "ambiguous_release", "")
	note := "Keep the original track order."
	answer := actionRequest{Choice: "12", Guidance: note}
	request := fixture.actionRequest(t, job.ID, "answer", answer)
	duplicate := fixture.actionRequest(t, job.ID, "answer", answer)
	response := httptest.NewRecorder()
	fixture.handler.ServeHTTP(response, request)
	if response.Code != http.StatusNoContent {
		t.Fatalf("submit answer: %d %s", response.Code, response.Body)
	}
	current, err := fixture.store.Get(context.Background(), job.ID)
	if err != nil || current.PendingAction != jobs.Reconsider || current.State != jobs.Observed ||
		current.SelectedReleaseID != 12 || current.Guidance != note || len(fixture.wakes) != 1 {
		t.Fatalf("answer not persisted: %+v, %v", current, err)
	}
	if len(fixture.listJobs(t, "view=inbox")) != 0 {
		t.Fatal("answered item remains in inbox")
	}
	response = httptest.NewRecorder()
	fixture.handler.ServeHTTP(response, duplicate)
	if response.Code != http.StatusConflict || len(fixture.wakes) != 1 {
		t.Fatalf("duplicate answer queued another review: %d", response.Code)
	}
}

func TestStoppedRepairsCanReturnToScheduledWork(t *testing.T) {
	for _, outcome := range []jobs.Outcome{jobs.OutcomeEvidenceChanged, jobs.OutcomeAlreadyReviewed} {
		t.Run(string(outcome), func(t *testing.T) {
			fixture := newFixture(t)
			job := addInboxJob(t, fixture, 100, "Stopped repair", jobs.Blocked, "", "")
			job.Outcome = outcome
			job.Plan = json.RawMessage(`{"action":"import_missing_tracks_v1"}`)
			job.PlanResult = &planning.Result{Outcome: planning.Repair}
			if err := fixture.store.FinishPlanning(context.Background(), job); err != nil {
				t.Fatal(err)
			}
			inbox := fixture.listJobs(t, "view=inbox")
			if len(inbox) != 1 || inbox[0].ID != job.ID {
				t.Fatalf("stopped repair is missing from the inbox: %+v", inbox)
			}
			response := httptest.NewRecorder()
			fixture.handler.ServeHTTP(response, fixture.actionRequest(t, job.ID, "answer", actionRequest{}))
			if response.Code != http.StatusNoContent {
				t.Fatalf("request another review: %d %s", response.Code, response.Body)
			}
			due, err := fixture.store.DueRepairs(context.Background(), jobs.Lidarr, time.Now().Add(time.Minute))
			if err != nil {
				t.Fatal(err)
			}
			for _, current := range due {
				if current.ID == job.ID && current.State == jobs.Observed && current.PendingAction == jobs.Reconsider {
					return
				}
			}
			t.Fatal("the requested review never became scheduled work")
		})
	}
}

func TestInboxRejectsUnavailableChoicesAndStaleEvidence(t *testing.T) {
	for _, scenario := range []string{"unknown choice", "new evidence", "cross-site", "missing token", "missing cookie"} {
		t.Run(scenario, func(t *testing.T) {
			fixture := newFixture(t)
			job := addInboxJob(t, fixture, 100, "Choose my release", jobs.Blocked, "ambiguous_release", "")
			answer := actionRequest{Choice: "12"}
			want := http.StatusConflict
			if scenario == "unknown choice" {
				answer.Choice = "999"
				want = http.StatusBadRequest
			}
			request := fixture.actionRequest(t, job.ID, "answer", answer)
			switch scenario {
			case "new evidence":
				job.SourceFingerprint = "case-b"
				if _, err := fixture.store.Observe(context.Background(), job); err != nil {
					t.Fatal(err)
				}
			case "cross-site":
				request.Header.Set("Origin", "https://other.invalid")
				want = http.StatusForbidden
			case "missing token":
				request.Header.Del("X-CSRF-Token")
				want = http.StatusForbidden
			case "missing cookie":
				request.Header.Del("Cookie")
				want = http.StatusForbidden
			}
			response := httptest.NewRecorder()
			fixture.handler.ServeHTTP(response, request)
			if response.Code != want || len(fixture.wakes) != 0 {
				t.Fatalf("invalid answer accepted: %d %s", response.Code, response.Body.String())
			}
		})
	}
}

func TestUnansweredQuestionSurvivesReturningInputs(t *testing.T) {
	fixture := newFixture(t)
	ctx := context.Background()
	job := addInboxJob(t, fixture, 100, "Edition question", jobs.Blocked, "ambiguous_release", "")
	job.SourceFingerprint = "case-b"
	job.Evidence = json.RawMessage(`{"case":{"releases":[]}}`)
	if _, err := fixture.store.Observe(ctx, job); err != nil {
		t.Fatal(err)
	}
	job.SourceFingerprint = "case-a-again"
	job.Evidence = json.RawMessage(releaseEvidence)
	if _, err := fixture.store.Observe(ctx, job); err != nil {
		t.Fatal(err)
	}
	response := fixture.get(fmt.Sprintf("/api/jobs/%d/question", job.ID))
	var saved jobResponse
	if err := json.Unmarshal(response.Body.Bytes(), &saved); err != nil {
		t.Fatal(err)
	}
	if response.Code != http.StatusOK || saved.Question == nil || saved.Question.Text != "Which edition should be imported?" {
		t.Fatalf("history lost unanswered question: %d %s", response.Code, response.Body.String())
	}
}

func TestRuntimeQuestionAndRetryKeepTheChosenFile(t *testing.T) {
	fixture := newFixture(t)
	ctx := context.Background()
	job, err := fixture.store.Observe(ctx, jobs.Job{
		Service: jobs.Radarr, QueueID: 100,
		Evidence: json.RawMessage(`{"case":{"radarr":{"movie":{"runtime_minutes":90}},"capabilities":[{"action":"manual_import_file_v1","file_id":"file_a"}]}}`),
		Answer:   planning.Answer{SelectedFileID: "file_a"},
	})
	if err != nil {
		t.Fatal(err)
	}
	job.State = jobs.Ready
	if err := fixture.store.FinishPlanning(ctx, job); err != nil {
		t.Fatal(err)
	}
	attempt, err := fixture.store.Start(ctx, job.ID, time.Now())
	if err != nil {
		t.Fatal(err)
	}
	attempt.State, attempt.Outcome = jobs.Blocked, jobs.OutcomeRuntimeMismatch
	attempt.Question = &planning.Question{Kind: planning.AcceptRuntime, AllowRuntime: true, RequireGuidance: true}
	if err := fixture.store.UpdateAttempt(ctx, attempt); err != nil {
		t.Fatal(err)
	}
	note := "I accept the shorter edition."
	answer := actionRequest{Guidance: note}
	submit := func(want int) {
		t.Helper()
		response := httptest.NewRecorder()
		fixture.handler.ServeHTTP(response, fixture.actionRequest(t, job.ID, "answer", answer))
		if response.Code != want {
			t.Fatalf("answer returned %d, want %d: %s", response.Code, want, response.Body)
		}
	}
	submit(http.StatusBadRequest)
	minutes := int64(20)
	answer.RuntimeMinutes = &minutes
	answer.Guidance = ""
	submit(http.StatusBadRequest)
	answer.Guidance = note
	submit(http.StatusNoContent)

	job, err = fixture.store.Get(ctx, job.ID)
	if err != nil {
		t.Fatal(err)
	}
	want := planning.Answer{SelectedFileID: "file_a", Guidance: note, RuntimeToleranceMS: 1_200_000}
	if job.Answer != want {
		t.Fatalf("runtime answer: %+v", job.Answer)
	}
	job.State, job.Outcome = jobs.Blocked, jobs.OutcomePlannerFailed
	job.PlanResult = &planning.Result{Outcome: planning.AskOperator, Question: planning.RetryPlanning()}
	if err := fixture.store.FinishPlanning(ctx, job); err != nil {
		t.Fatal(err)
	}
	answer = actionRequest{}
	submit(http.StatusNoContent)
	retried, err := fixture.store.Get(ctx, job.ID)
	if err != nil || retried.Answer != want {
		t.Fatalf("retry lost the operator answer: %+v, %v", retried.Answer, err)
	}
}
