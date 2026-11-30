package mediajoin

import (
	"cmp"
	"context"
	"errors"
	"fmt"
	"os"
	"slices"
	"strconv"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/ffprobe"
)

func (runner *Runner) planStreams(ctx context.Context, parts []*os.File) ([]controller.ProbeEvidence, controller.JoinStreamPlan, error) {
	probes := make([]controller.ProbeEvidence, len(parts))
	for index, part := range parts {
		probe, err := runner.prober.ProbeFile(ctx, part)
		if err != nil {
			var failure *ffprobe.Failure
			if errors.Is(err, context.DeadlineExceeded) {
				err = &Failure{Kind: FailureTimeout, cause: err}
			} else if errors.As(err, &failure) {
				kind := FailureExecution
				if failure.Kind == ffprobe.FailureTimeout {
					kind = FailureTimeout
				}
				err = &Failure{Kind: kind, Diagnostics: failure.Diagnostics, cause: err}
			}
			return nil, controller.JoinStreamPlan{}, fmt.Errorf("inspect part %d: %w", index+1, err)
		}
		slices.SortFunc(probe.Streams, func(left, right controller.ProbeStream) int {
			return cmp.Compare(left.Index, right.Index)
		})
		probes[index] = probe
	}
	plan := controller.PlanJoinStreams(probes)
	return probes, plan, nil
}

func audioArguments(probe controller.ProbeEvidence, conversions []controller.AudioConversion) []string {
	var arguments []string
	for _, conversion := range conversions {
		position := strconv.Itoa(conversion.StreamPosition)
		source := probe.Streams[conversion.StreamPosition]
		channels := controller.AudioChannelNames(*source.ChannelLayout)
		mapping := []string{conversion.ChannelLayout}
		for _, channel := range controller.AudioChannelNames(conversion.ChannelLayout) {
			input := "0*" + channels[0]
			if slices.Contains(channels, channel) {
				input = channel
			}
			mapping = append(mapping, channel+"="+input)
		}
		arguments = append(arguments,
			"-c:"+position, "flac", "-sample_fmt:"+position, "s32",
			"-filter:"+position, "pan="+strings.Join(mapping, "|"),
		)
	}
	return arguments
}
