package mediajoin

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/commanddiagnostics"
	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/ffprobe"
	"github.com/booxter/nix-config/media-repair/internal/joinverification"
	"github.com/booxter/nix-config/media-repair/internal/telemetry"
	workercontracts "github.com/booxter/nix-config/media-repair/worker/contracts"
	"go.opentelemetry.io/otel/attribute"
)

const (
	firstInheritedDescriptor = 3
	commandWaitDelay         = 5 * time.Second
)

type FailureKind string

const (
	FailureTimeout       FailureKind = "timeout"
	FailureExecution     FailureKind = "join_error"
	FailureInvalidOutput FailureKind = "invalid_output"
)

type Diagnostics = commanddiagnostics.Diagnostics

type Result struct {
	SizeBytes   int64
	Diagnostics Diagnostics
}

type Failure struct {
	Kind        FailureKind
	Diagnostics Diagnostics
	cause       error
}

func (failure *Failure) Error() string {
	message := failure.description()
	if failure.cause != nil {
		message += ": " + failure.cause.Error()
	}
	if failure.Diagnostics.Text != "" {
		message += fmt.Sprintf("; ffmpeg: %q", failure.Diagnostics.Text)
	}
	return message
}

func (failure *Failure) description() string {
	switch failure.Kind {
	case FailureTimeout:
		return "media join timed out"
	case FailureExecution:
		return "media join failed"
	case FailureInvalidOutput:
		return "media join produced invalid output"
	default:
		return "media join failed with an unknown error"
	}
}

func (failure *Failure) Unwrap() error {
	return failure.cause
}

type Joiner interface {
	Join(
		context.Context,
		[]*os.File,
		*os.File,
		workercontracts.OutputContainer,
	) (Result, error)
}

type Runner struct {
	executable string
	timeout    time.Duration
	prober     PacketProber
}

type PacketProber interface {
	ProbeFile(context.Context, *os.File) (controller.ProbeEvidence, error)
	Timeline(context.Context, *os.File) (ffprobe.Timeline, error)
}

var _ Joiner = (*Runner)(nil)

func NewRunner(executable string, timeout time.Duration, prober PacketProber) (*Runner, error) {
	if executable == "" || strings.ContainsRune(executable, '\x00') ||
		!filepath.IsAbs(executable) || filepath.Clean(executable) != executable {
		return nil, fmt.Errorf("ffmpeg executable must be an absolute clean path")
	}
	if timeout <= 0 {
		return nil, fmt.Errorf("media join timeout must be positive")
	}
	if prober == nil {
		return nil, fmt.Errorf("packet timing probe is required")
	}
	return &Runner{executable: executable, timeout: timeout, prober: prober}, nil
}

// Join concatenates parts in the supplied order into an empty output file.
// It neither closes nor removes any caller-owned file.
func (runner *Runner) Join(
	ctx context.Context,
	parts []*os.File,
	output *os.File,
	container workercontracts.OutputContainer,
) (Result, error) {
	return runner.join(ctx, parts, output, container, nil)
}

type Chapter struct {
	StartMS int64
	EndMS   int64
}

type PartMetadata struct {
	DurationMS int64
	Chapters   []Chapter
}

// JoinDVD keeps navigation chapters from every remuxed title. The same part
// durations establish the media boundaries and the chapter offsets.
func (runner *Runner) JoinDVD(
	ctx context.Context, parts []*os.File, output *os.File, metadata []PartMetadata,
) (Result, error) {
	if len(parts) != len(metadata) {
		return Result{}, fmt.Errorf("DVD join needs metadata for every part")
	}
	return runner.join(ctx, parts, output, workercontracts.OutputContainerMKV, metadata)
}

func (runner *Runner) join(
	ctx context.Context, parts []*os.File, output *os.File,
	container workercontracts.OutputContainer, metadata []PartMetadata,
) (Result, error) {
	format, err := outputFormat(container)
	if err != nil {
		return Result{}, err
	}
	if err := validateRunner(ctx, runner); err != nil {
		return Result{}, err
	}
	if err := prepareFiles(parts, output); err != nil {
		return Result{}, err
	}

	joinContext, cancel := context.WithTimeout(ctx, runner.timeout)
	defer cancel()

	probes, plan, err := runner.planStreams(joinContext, parts)
	if err != nil {
		return Result{}, err
	}
	if len(plan.Audio) > 0 && container != workercontracts.OutputContainerMKV {
		return Result{}, fmt.Errorf("audio layout normalization requires Matroska output")
	}
	normalized, cleanup, err := runner.normalize(joinContext, parts, output, format, probes, plan)
	if err != nil {
		return Result{}, err
	}
	defer cleanup()

	timelines := make([]ffprobe.Timeline, len(parts))
	for index, part := range parts {
		phase, span := telemetry.StartPhase(joinContext, "source packet scan", attribute.Int("part", index+1))
		timelines[index], err = runner.prober.Timeline(phase, part)
		telemetry.EndPhase(phase, span, err)
		if err != nil {
			return Result{}, fmt.Errorf("read source part %d timing: %w", index+1, err)
		}
		if len(plan.Audio) > 0 {
			timeline, err := runner.prober.Timeline(joinContext, normalized[index])
			if err != nil {
				return Result{}, err
			}
			if err := joinverification.ValidateAudioNormalization(timelines[index], timeline, plan.Audio); err != nil {
				return Result{}, fmt.Errorf("normalized part %d: %w", index+1, err)
			}
			timelines[index] = timeline
		}
		if _, err := normalized[index].Seek(0, io.SeekStart); err != nil {
			return Result{}, err
		}
	}

	manifest := concatManifest(len(parts), metadata)
	outputDescriptor := firstInheritedDescriptor + len(parts)
	arguments := []string{
		"-hide_banner",
		"-loglevel", "warning",
		"-nostdin",
		"-y",
	}
	if metadata != nil {
		// The concat script already sets chapter times on the full timeline.
		// Keep FFmpeg from shifting them by the first stream's start time.
		arguments = append(arguments, "-copyts")
	}
	arguments = append(arguments,
		"-f", "concat",
		"-safe", "0",
		"-protocol_whitelist", "fd,pipe",
		"-i", "pipe:0",
		"-map", "0",
		"-map_metadata", "0",
		"-map_chapters", "0",
		"-copy_unknown",
		"-c", "copy",
		"-f", format,
		"-fd", strconv.Itoa(outputDescriptor),
		"fd:",
	)
	phase, span := telemetry.StartPhase(joinContext, "concatenate")
	command := exec.CommandContext(phase, runner.executable, arguments...)
	command.WaitDelay = commandWaitDelay
	command.Stdin = strings.NewReader(manifest)
	command.Stdout = io.Discard
	command.ExtraFiles = append(append([]*os.File(nil), normalized...), output)
	diagnosticOutput := commanddiagnostics.NewRecorder()
	command.Stderr = diagnosticOutput
	err = command.Run()
	if err != nil {
		telemetry.EndPhase(phase, span, commanddiagnostics.Attach(err, diagnosticOutput.Diagnostics()))
	} else {
		telemetry.EndPhase(phase, span, nil)
	}
	if err != nil {
		diagnostics := diagnosticOutput.Diagnostics()
		if ctx.Err() != nil {
			return Result{}, commanddiagnostics.Attach(ctx.Err(), diagnostics)
		}
		if errors.Is(joinContext.Err(), context.DeadlineExceeded) {
			return Result{}, &Failure{
				Kind: FailureTimeout, Diagnostics: diagnostics,
				cause: commanddiagnostics.Attach(err, diagnostics),
			}
		}
		return Result{}, &Failure{
			Kind: FailureExecution, Diagnostics: diagnostics,
			cause: commanddiagnostics.Attach(err, diagnostics),
		}
	}
	diagnostics := diagnosticOutput.Diagnostics()

	phase, span = telemetry.StartPhase(joinContext, "flush output")
	err = output.Sync()
	telemetry.EndPhase(phase, span, err)
	if err != nil {
		return Result{}, &Failure{
			Kind: FailureInvalidOutput, Diagnostics: diagnostics, cause: err,
		}
	}
	info, err := output.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Size() <= 0 {
		return Result{}, &Failure{
			Kind: FailureInvalidOutput, Diagnostics: diagnostics, cause: err,
		}
	}
	if _, err := output.Seek(0, io.SeekStart); err != nil {
		return Result{}, &Failure{
			Kind: FailureInvalidOutput, Diagnostics: diagnostics, cause: err,
		}
	}
	phase, span = telemetry.StartPhase(joinContext, "output packet scan")
	joinedTimeline, err := runner.prober.Timeline(phase, output)
	telemetry.EndPhase(phase, span, err)
	if err != nil {
		return Result{}, fmt.Errorf("read joined packet timing: %w", err)
	}
	phase, span = telemetry.StartPhase(joinContext, "validate packet timing")
	err = joinverification.ValidateTimeline(timelines, joinedTimeline)
	telemetry.EndPhase(phase, span, err)
	if err != nil {
		return Result{}, &Failure{
			Kind: FailureInvalidOutput, Diagnostics: diagnostics,
			cause: fmt.Errorf("joined packet timing rejected: %w", err),
		}
	}
	if _, err := output.Seek(0, io.SeekStart); err != nil {
		return Result{}, err
	}
	return Result{SizeBytes: info.Size(), Diagnostics: diagnostics}, nil
}

func validateRunner(ctx context.Context, runner *Runner) error {
	if runner == nil || runner.executable == "" || runner.timeout <= 0 {
		return fmt.Errorf("media join runner is not configured")
	}
	return ctx.Err()
}

func outputFormat(container workercontracts.OutputContainer) (string, error) {
	switch container {
	case workercontracts.OutputContainerAVI:
		return "avi", nil
	case workercontracts.OutputContainerMKV:
		return "matroska", nil
	case workercontracts.OutputContainerMP4:
		return "mp4", nil
	default:
		return "", fmt.Errorf("unsupported output container %q", container)
	}
}

func prepareFiles(parts []*os.File, output *os.File) error {
	if len(parts) < 2 {
		return fmt.Errorf("media join requires at least two parts")
	}
	if output == nil {
		return fmt.Errorf("media join output is required")
	}
	outputInfo, err := output.Stat()
	if err != nil {
		return fmt.Errorf("inspect media join output: %w", err)
	}
	if !outputInfo.Mode().IsRegular() || outputInfo.Size() != 0 {
		return fmt.Errorf("media join output must be an empty regular file")
	}

	partInfo := make([]os.FileInfo, len(parts))
	for index, part := range parts {
		if part == nil {
			return fmt.Errorf("media join part %d is required", index)
		}
		info, err := part.Stat()
		if err != nil {
			return fmt.Errorf("inspect media join part %d: %w", index, err)
		}
		if !info.Mode().IsRegular() || info.Size() <= 0 {
			return fmt.Errorf("media join part %d must be a non-empty regular file", index)
		}
		if os.SameFile(info, outputInfo) {
			return fmt.Errorf("media join output aliases part %d", index)
		}
		for previous := 0; previous < index; previous++ {
			if os.SameFile(info, partInfo[previous]) {
				return fmt.Errorf("media join part %d duplicates part %d", index, previous)
			}
		}
		if _, err := part.Seek(0, io.SeekStart); err != nil {
			return fmt.Errorf("seek media join part %d: %w", index, err)
		}
		partInfo[index] = info
	}
	if _, err := output.Seek(0, io.SeekStart); err != nil {
		return fmt.Errorf("seek media join output: %w", err)
	}
	return nil
}

func concatManifest(partCount int, metadata []PartMetadata) string {
	var manifest strings.Builder
	manifest.WriteString("ffconcat version 1.0\n")
	for index := range partCount {
		// The fd protocol deliberately refuses descriptor numbers in its URL.
		// A per-file concat option binds each inherited descriptor without a path.
		_, _ = fmt.Fprintf(
			&manifest,
			"file fd:\noption fd %d\n",
			firstInheritedDescriptor+index,
		)
		if metadata != nil {
			_, _ = fmt.Fprintf(&manifest, "duration %dms\n", metadata[index].DurationMS)
		}
	}
	var offset int64
	chapterID := 0
	for _, part := range metadata {
		for _, chapter := range part.Chapters {
			chapterID++
			_, _ = fmt.Fprintf(&manifest, "chapter %d %dms %dms\n",
				chapterID, offset+chapter.StartMS, offset+chapter.EndMS)
		}
		offset += part.DurationMS
	}
	return manifest.String()
}
