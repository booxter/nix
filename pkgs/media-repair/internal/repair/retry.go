package repair

import (
	"errors"
	"net"
	"net/http"
	"syscall"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
)

var errQueueItemAbsent = errors.New("download is not currently visible in the queue")

type preparationRetry struct {
	cause   error
	at      time.Time
	outcome jobs.Outcome
}

func (err *preparationRetry) Error() string { return err.cause.Error() }
func (err *preparationRetry) Unwrap() error { return err.cause }

// Give the media service time to finish its own pending import before Repairr takes over.
type ImportGracePeriod struct {
	Duration time.Duration
	Now      func() time.Time
}

// The scheduler checks the last observation. Authorization checks again with the live queue state.
func (grace ImportGracePeriod) CheckImportState(state string, stableSince time.Time) error {
	if state == "importPending" {
		deadline := stableSince.Add(grace.Duration)
		if grace.Now().Before(deadline) {
			return &preparationRetry{
				cause: errors.New("waiting for the media service to import"),
				at:    deadline, outcome: jobs.OutcomeImportPending,
			}
		}
	}
	return nil
}

// The shared preparation pipeline applies this only to repeatable read steps.
func retryableRead(err error) error {
	var network net.Error
	if errors.Is(err, errQueueItemAbsent) || (errors.As(err, &network) && network.Timeout()) ||
		errors.Is(err, syscall.ECONNREFUSED) || errors.Is(err, syscall.ECONNRESET) {
		return &preparationRetry{cause: err}
	}

	var response interface{ HTTPStatus() int }
	if errors.As(err, &response) {
		switch response.HTTPStatus() {
		case http.StatusRequestTimeout, http.StatusTooManyRequests, http.StatusBadGateway,
			http.StatusServiceUnavailable, http.StatusGatewayTimeout:
			return &preparationRetry{cause: err}
		}
	}
	return err
}
