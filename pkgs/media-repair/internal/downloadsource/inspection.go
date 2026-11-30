package downloadsource

import (
	"context"
	"fmt"
	"slices"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/workspaces"
)

type SavedSource struct {
	Correlation controller.DownloadCorrelation
	Workspace   workspaces.Snapshot
}

type Inspection struct {
	Supported   bool
	CanLookUp   bool
	Correlation *controller.DownloadCorrelation
	Recovered   bool
}

// Inspect checks the download client independently of the media service.
// A verified workspace can survive both source cleanup and expired client history.
func Inspect(ctx context.Context, resolver controller.DownloadResolver, subject controller.DownloadSubject, saved *SavedSource) (Inspection, error) {
	result := Inspection{Supported: resolver.Supports(subject.Protocol, subject.DownloadClient)}
	result.CanLookUp = result.Supported && subject.DownloadID != "" &&
		subject.DownloadID == strings.TrimSpace(subject.DownloadID) && !strings.ContainsRune(subject.DownloadID, '\x00')
	if !result.CanLookUp {
		return result, nil
	}
	download, found, readErr := resolver.Resolve(ctx, subject)
	if readErr == nil && found {
		correlation := controller.CorrelateDownload(subject, download)
		result.Correlation = &correlation
		if !correlation.Eligible() {
			return result, nil
		}
	}
	if saved != nil {
		recovered, err := recoverMissingSource(ctx, subject, *saved, result.Correlation)
		if err != nil {
			return Inspection{}, err
		}
		if recovered {
			if result.Correlation == nil {
				correlation := controller.CorrelateDownload(subject, saved.Correlation.Download)
				result.Correlation = &correlation
			}
			result.Recovered = true
			return result, nil
		}
	}
	if readErr != nil {
		return Inspection{}, fmt.Errorf("read download: %w", readErr)
	}
	return result, nil
}

func recoverMissingSource(ctx context.Context, subject controller.DownloadSubject, saved SavedSource, current *controller.DownloadCorrelation) (bool, error) {
	missing, err := workspaces.SourceMissing(subject.OutputPath)
	if err != nil || !missing {
		return false, err
	}
	previous := saved.Correlation.Subject
	if !saved.Correlation.Eligible() || !saved.Correlation.Download.MatchesID(subject.DownloadID) ||
		previous.Protocol != subject.Protocol || previous.DownloadClient != subject.DownloadClient ||
		previous.OutputPath != subject.OutputPath {
		return false, fmt.Errorf("stored workspace changed download identity")
	}
	if current != nil && (current.Download.ContentOwnership != saved.Correlation.Download.ContentOwnership ||
		!slices.Equal(selectedFiles(current.Download), selectedFiles(saved.Correlation.Download))) {
		return false, fmt.Errorf("download file selection changed after workspace preparation")
	}
	if err := saved.Workspace.Verify(ctx); err != nil {
		return false, err
	}
	return true, nil
}

type selectedFile struct {
	path string
	size int64
}

func selectedFiles(download controller.Download) []selectedFile {
	var files []selectedFile
	for _, file := range download.Files {
		if file.Selected {
			files = append(files, selectedFile{path: file.Path, size: file.LengthBytes})
		}
	}
	slices.SortFunc(files, func(left, right selectedFile) int { return strings.Compare(left.path, right.path) })
	return files
}

func (inspection Inspection) Findings() []string {
	if inspection.Correlation == nil {
		if inspection.CanLookUp {
			return []string{"download_not_found"}
		}
		return nil
	}
	var findings []string
	for _, reason := range inspection.Correlation.RejectionReasons {
		findings = append(findings, string(reason))
	}
	return findings
}
