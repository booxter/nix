package casebuilder

import (
	"maps"
	"reflect"
	"slices"
	"time"

	"github.com/booxter/nix-config/media-repair/contracts"
	"github.com/booxter/nix-config/media-repair/internal/controller"
)

// ForSavedPlan checks fresh evidence against the case the planner actually saw.
// Radarr giving up its pending import changes the case hash even if every file
// and import option stayed the same.
func (fresh Assembly) ForSavedPlan(planned Assembly) (Assembly, bool) {
	comparison := fresh
	if planned.Request.Radarr.Failure.TrackedDownloadState == "importPending" &&
		fresh.Request.Radarr.Failure.TrackedDownloadState == "importBlocked" &&
		fresh.LocalSnapshot.Observation.Queue.TrackedDownloadState == "importBlocked" {
		comparison.Request.Radarr.Failure.TrackedDownloadState = "importPending"
		comparison.LocalSnapshot.Observation.Queue.TrackedDownloadState = "importPending"
		id, err := contracts.CalculateCaseID(comparison.Request)
		if err != nil {
			return Assembly{}, false
		}
		comparison.Request.CaseID = id
		comparison.LocalSnapshot.CaseID = id
	}
	if !sameCaseState(planned, comparison) {
		return Assembly{}, false
	}

	// The decision refers to the original request. Run its safety checks with
	// the current queue record, file bindings and manual-import rejections.
	fresh.Request = comparison.Request
	fresh.LocalSnapshot.CaseID = comparison.Request.CaseID
	return fresh, true
}

func sameCaseState(left, right Assembly) bool {
	leftRequest := left.Request
	rightRequest := right.Request
	leftRequest.ObservedAt = rightRequest.ObservedAt

	leftSnapshot := left.LocalSnapshot
	rightSnapshot := right.LocalSnapshot
	leftSnapshot.Observation.ObservedAt = rightSnapshot.Observation.ObservedAt
	leftSnapshot = snapshotForComparison(leftSnapshot)
	rightSnapshot = snapshotForComparison(rightSnapshot)

	return reflect.DeepEqual(leftRequest, rightRequest) &&
		reflect.DeepEqual(leftSnapshot, rightSnapshot)
}

// Persisted plans use stable file identities across remounts. Execution keeps
// the fresh snapshot's device numbers and reason codes for live safety checks.
// Rejection messages remain part of case identity.
func snapshotForComparison(snapshot LocalSnapshot) LocalSnapshot {
	// Published-file imports use the latest grab's full quality revision
	// and language IDs. Compare those even when the displayed names match.
	grab := snapshot.Observation.latestGrab()
	snapshot.Observation.History = nil
	if grab != nil {
		release := *grab
		release.ID = 0
		release.OccurredAt = time.Time{}
		snapshot.Observation.History = []controller.RadarrHistoryEvent{release}
	}

	files := slices.Clone(snapshot.Observation.Inventory.Files)
	for index := range files {
		files[index].Fingerprint.Device = 0
	}
	snapshot.Observation.Inventory.Files = files
	snapshot.ManualImportBindings = maps.Clone(snapshot.ManualImportBindings)
	for id, binding := range snapshot.ManualImportBindings {
		binding.ExpectedFingerprint.Device = 0
		snapshot.ManualImportBindings[id] = binding
	}

	imports := make([]controller.RadarrManualImport, len(snapshot.Observation.ManualImports))
	copy(imports, snapshot.Observation.ManualImports)
	for importIndex := range imports {
		rejections := make(
			[]controller.RadarrManualImportRejection,
			len(imports[importIndex].Rejections),
		)
		copy(rejections, imports[importIndex].Rejections)
		for rejectionIndex := range rejections {
			rejections[rejectionIndex].Code = ""
		}
		imports[importIndex].Rejections = rejections
	}
	snapshot.Observation.ManualImports = imports
	return snapshot
}
