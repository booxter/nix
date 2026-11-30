package pipeline

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"time"
)

// CollectionFlow defines how to turn a queue entry into a case for the planner.
// Validators share the result of one lookup per entry.
type CollectionFlow[Clients, Entry, Resolved, Case any] struct {
	Acquire    func(Clients, context.Context) (func(), error)
	Resolve    func(Clients, context.Context, Entry) (Resolved, error)
	Validators Validators[Resolved]
	Collect    func(Clients, context.Context, Resolved) (Case, error)
}

type Validators[Resolved any] []func(Resolved) []string

// findings collects all reasons to skip an entry. Two checks can flag the
// same problem, so each reason appears only once in the report.
func (validators Validators[Resolved]) findings(resolved Resolved) []string {
	var findings []string
	for _, validate := range validators {
		for _, finding := range validate(resolved) {
			if !slices.Contains(findings, finding) {
				findings = append(findings, finding)
			}
		}
	}
	return findings
}

// Result holds one of three things: the collected case, the reasons an entry
// was skipped, or the error that prevented inspection.
type Result[Case any] struct {
	Case     *Case
	Findings []string
	Err      error
}

// Collectors can record unfinished optional evidence when this budget expires.
// A deadline imposed by the caller must still cancel the whole inspection.
var ErrCollectionTimeout = errors.New("collection time limit reached")

// ScanQueue continues after an error on one entry. A queue read error, cancellation,
// or failure to report a result stops the whole scan.
func ScanQueue[Entry, Case any](
	ctx context.Context,
	discover func(context.Context) ([]Entry, error),
	inspect func(context.Context, Entry) Result[Case],
	report func(Entry, Result[Case]) error,
) error {
	entries, err := discover(ctx)
	if err != nil {
		return fmt.Errorf("read queue: %w", err)
	}
	for _, entry := range entries {
		if err := ctx.Err(); err != nil {
			return err
		}
		result := inspect(ctx, entry)
		// If shutdown interrupted this entry, stop before reporting it as a failure.
		if err := ctx.Err(); err != nil {
			return err
		}
		if err := report(entry, result); err != nil {
			return err
		}
	}
	return nil
}

// Inspect collects one entry from an already-discovered queue. An entry with
// eligibility findings stops before any facts are collected for the planner.
func (flow CollectionFlow[Clients, Entry, Resolved, Case]) Inspect(
	ctx context.Context,
	clients Clients,
	entry Entry,
	limit time.Duration,
) Result[Case] {
	if err := ctx.Err(); err != nil {
		return Result[Case]{Err: err}
	}
	if limit <= 0 {
		return Result[Case]{Err: fmt.Errorf("collection timeout must be positive")}
	}
	collectionCtx, cancel := context.WithTimeoutCause(ctx, limit, ErrCollectionTimeout)
	defer cancel()
	release, err := flow.Acquire(clients, collectionCtx)
	if err != nil {
		return Result[Case]{Err: err}
	}
	defer release()

	resolved, err := flow.Resolve(clients, collectionCtx, entry)
	if err != nil {
		return Result[Case]{Err: fmt.Errorf("resolve queue entry: %w", err)}
	}
	if err := collectionCtx.Err(); err != nil {
		return Result[Case]{Err: err}
	}

	if findings := flow.Validators.findings(resolved); len(findings) > 0 {
		return Result[Case]{Findings: findings}
	}

	collected, err := flow.Collect(clients, collectionCtx, resolved)
	if err := ctx.Err(); err != nil {
		return Result[Case]{Err: err}
	}
	if err != nil {
		return Result[Case]{Err: fmt.Errorf("collect facts: %w", err)}
	}
	return Result[Case]{Case: &collected}
}
