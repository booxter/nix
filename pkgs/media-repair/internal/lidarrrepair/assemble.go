package lidarrrepair

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/lidarr"
	"github.com/booxter/nix-config/media-repair/lidarrcontracts"
	workercontracts "github.com/booxter/nix-config/media-repair/worker/contracts"
	"github.com/booxter/nix-config/media-repair/worker/materialize"
)

const (
	maximumAssessmentIDs = 32
	maximumQueueMessages = 256
	maximumReleaseNames  = 64
)

// Match Lidarr's import suggestions to the prepared files by path. Each file
// gets one ID that both the planner and the import executor can refer to.
func assembleAlbum(
	observedAt time.Time,
	queue lidarr.QueueRecord,
	workspace albumWorkspace,
	facts albumFacts,
) (lidarrcontracts.Case, []ImportBinding, error) {
	importsByPath := make(map[string]lidarr.ManualImport, len(facts.imports))
	for _, item := range facts.imports {
		if _, duplicate := importsByPath[item.Path]; duplicate {
			return lidarrcontracts.Case{}, nil, fmt.Errorf("duplicate Lidarr assessment for %q", item.Path)
		}
		importsByPath[item.Path] = item
	}
	assessments := make([]lidarrcontracts.Assessment, 0, len(workspace.files))
	bindings := make([]ImportBinding, 0, len(workspace.files))
	artifactIDs := make([]string, 0, len(workspace.files))
	for _, artifact := range workspace.files {
		path := filepath.Join(workspace.root, filepath.FromSlash(artifact.RelativePath))
		item, found := importsByPath[path]
		if !found {
			return lidarrcontracts.Case{}, nil, fmt.Errorf(
				"Lidarr did not assess workspace file %q", artifact.RelativePath,
			)
		}
		assessments = append(assessments, contractAssessment(artifact.ArtifactID, item))
		binding := bindingFromImport(artifact.ArtifactID, item, queue.DownloadID)
		binding.CueSegment = workspace.cueSegments[artifact.ArtifactID]
		facts.assessReplacement(&binding, item, artifact)
		bindings = append(bindings, binding)
		artifactIDs = append(artifactIDs, artifact.ArtifactID)
	}
	return assembleCase(
		observedAt, queue, facts, workspace.files, assessments, bindings, artifactIDs,
	)
}

func assembleCase(
	observedAt time.Time,
	queue lidarr.QueueRecord,
	facts albumFacts,
	artifacts []lidarrcontracts.Artifact,
	assessments []lidarrcontracts.Assessment,
	bindings []ImportBinding,
	artifactIDs []string,
) (lidarrcontracts.Case, []ImportBinding, error) {
	album, tracks := facts.album, facts.tracks
	if queue.AlbumID == nil || queue.ArtistID == nil || album.ID != *queue.AlbumID ||
		album.ArtistID != *queue.ArtistID || len(artifacts) == 0 {
		return lidarrcontracts.Case{}, nil, fmt.Errorf("Lidarr repair evidence is incomplete")
	}

	releases := make([]lidarrcontracts.Release, len(album.Releases))
	releaseTrackCounts := make(map[int64]int, len(album.Releases))
	for index, release := range album.Releases {
		releases[index] = lidarrcontracts.Release{
			ReleaseID: release.ID, ForeignReleaseID: release.ForeignReleaseID,
			Title: release.Title, Disambiguation: release.Disambiguation,
			Format:      release.Format,
			Countries:   normalizedTextList(release.Countries, maximumReleaseNames),
			Labels:      normalizedTextList(release.Labels, maximumReleaseNames),
			TrackCount:  release.TrackCount,
			MediumCount: release.MediumCount, Monitored: release.Monitored,
		}
		releaseTrackCounts[release.ID] = release.TrackCount
	}
	contractTracks := make([]lidarrcontracts.Track, len(tracks))
	for index, track := range tracks {
		if _, found := releaseTrackCounts[track.ReleaseID]; !found {
			return lidarrcontracts.Case{}, nil, fmt.Errorf(
				"Lidarr track %d belongs to unknown release %d", track.ID, track.ReleaseID,
			)
		}
		contractTracks[index] = lidarrcontracts.Track{
			TrackID: track.ID, ReleaseID: track.ReleaseID, Number: track.TrackNumber,
			AbsoluteNumber: track.AbsoluteTrackNumber, MediumNumber: track.MediumNumber,
			Title: track.Title, DurationMS: track.DurationMS, HasFile: track.HasFile,
		}
	}
	if len(releases) == 0 || len(contractTracks) == 0 {
		return lidarrcontracts.Case{}, nil, fmt.Errorf("Lidarr album has no release or track candidates")
	}
	capabilities, err := buildImportCapabilities(album.ID, releases, contractTracks, artifactIDs, bindings)
	if err != nil {
		return lidarrcontracts.Case{}, nil, err
	}

	repairCase := lidarrcontracts.Case{
		SchemaVersion: lidarrcontracts.SchemaVersion, ObservedAt: observedAt.UTC(),
		Grab: facts.grab,
		Queue: lidarrcontracts.Queue{
			QueueID: queue.ID, Title: queue.Title, DownloadRef: opaqueDownloadRef(queue.DownloadID),
			Messages: queueMessages(queue),
		},
		Album: lidarrcontracts.Album{
			AlbumID: album.ID, ArtistID: album.ArtistID, Artist: album.ArtistName,
			Title: album.Title, Monitored: album.Monitored,
		},
		Releases: releases, Tracks: contractTracks, Artifacts: artifacts,
		Assessments:  assessments,
		Capabilities: capabilities,
	}
	caseID, err := lidarrcontracts.CalculateCaseID(repairCase)
	if err != nil {
		return lidarrcontracts.Case{}, nil, err
	}
	repairCase.CaseID = caseID
	if _, err := lidarrcontracts.EncodeCase(repairCase); err != nil {
		return lidarrcontracts.Case{}, nil, err
	}
	return repairCase, bindings, nil
}

func buildImportCapabilities(
	albumID int64,
	releases []lidarrcontracts.Release,
	tracks []lidarrcontracts.Track,
	artifactIDs []string,
	bindings []ImportBinding,
) ([]lidarrcontracts.Capability, error) {
	upgrades := make(map[int64]bool)
	for _, binding := range bindings {
		if binding.UpgradeTrackID > 0 {
			upgrades[binding.UpgradeTrackID] = true
		}
	}
	trackCountByRelease := make(map[int64]int, len(releases))
	targets := make(map[int64][]int64, len(releases))
	albumHasFiles := false
	for _, track := range tracks {
		trackCountByRelease[track.ReleaseID]++
		if track.HasFile {
			albumHasFiles = true
		}
		if !track.HasFile || upgrades[track.TrackID] {
			targets[track.ReleaseID] = append(
				targets[track.ReleaseID], track.TrackID,
			)
		}
	}

	capabilities := make([]lidarrcontracts.Capability, 0, len(releases))
	for _, release := range releases {
		if trackCountByRelease[release.ReleaseID] != release.TrackCount {
			return nil, fmt.Errorf(
				"Lidarr release %d advertises %d tracks but returned %d",
				release.ReleaseID, release.TrackCount, trackCountByRelease[release.ReleaseID],
			)
		}
		ids := targets[release.ReleaseID]
		if len(ids) == 0 || (albumHasFiles && !release.Monitored) {
			continue
		}
		capabilities = append(capabilities, lidarrcontracts.Capability{
			Action:       string(lidarrcontracts.ActionImportMissingTracks),
			CapabilityID: fmt.Sprintf("capability:import_missing_tracks:%d", release.ReleaseID),
			AlbumID:      albumID,
			ArtifactIDs:  append([]string(nil), artifactIDs...),
			ReleaseID:    release.ReleaseID,
			TrackIDs:     ids,
		})
	}
	return capabilities, nil
}

func contractArtifact(artifact materialize.Artifact, artifactID string) lidarrcontracts.Artifact {
	evidence := *artifact.Evidence
	tags := append(contractTags(evidence.Format.Tags), streamTags(evidence.Streams)...)
	return lidarrcontracts.Artifact{
		ArtifactID: artifactID, RelativePath: artifact.RelativePath,
		Fingerprint: artifact.Fingerprint, SizeBytes: artifact.SizeBytes,
		DurationMS: effectiveDuration(evidence), Formats: append([]string(nil), evidence.Format.Names...),
		Tags: tags, Streams: contractStreams(evidence.Streams),
	}
}

func caseArtifactID(index int) string {
	return fmt.Sprintf("artifact:%d", index+1)
}

func contractAssessment(artifactID string, item lidarr.ManualImport) lidarrcontracts.Assessment {
	result := lidarrcontracts.Assessment{
		ArtifactID:      artifactID,
		TrackIDs:        normalizedPositiveInt64List(item.TrackIDs, maximumAssessmentIDs),
		TagTrackNumbers: []int{}, Rejections: make([]string, len(item.Rejections)),
	}
	if item.AlbumID > 0 {
		result.AlbumID = pointer(item.AlbumID)
	}
	if item.AlbumReleaseID > 0 {
		result.ReleaseID = pointer(item.AlbumReleaseID)
	}
	if item.AudioTags != nil {
		result.TagTitle = optionalText(item.AudioTags.Title)
		result.TagArtist = optionalText(item.AudioTags.Artist)
		result.TagAlbum = optionalText(item.AudioTags.Album)
		result.TagTrackNumbers = normalizedPositiveIntList(
			item.AudioTags.TrackNumbers, maximumAssessmentIDs,
		)
	}
	for index, rejection := range item.Rejections {
		result.Rejections[index] = rejection.Type + ": " + rejection.Reason
	}
	return result
}

func contractTags(tags []workercontracts.TagElement) []lidarrcontracts.Tag {
	result := make([]lidarrcontracts.Tag, 0, len(tags))
	for _, tag := range tags {
		name := strings.TrimSpace(string(tag.Name))
		value := strings.TrimSpace(tag.Value)
		if name != "" && value != "" {
			result = append(result, lidarrcontracts.Tag{Name: name, Value: value})
		}
	}
	return result
}

func streamTags(streams []workercontracts.StreamElement) []lidarrcontracts.Tag {
	var result []lidarrcontracts.Tag
	for _, stream := range streams {
		result = append(result, contractTags(stream.Tags)...)
	}
	return result
}

func contractStreams(streams []workercontracts.StreamElement) []lidarrcontracts.Stream {
	result := make([]lidarrcontracts.Stream, len(streams))
	for index, stream := range streams {
		kind := "other"
		if stream.Kind != nil {
			kind = string(*stream.Kind)
		}
		result[index] = lidarrcontracts.Stream{
			Kind: kind, Codec: stream.CodecName, SampleRateHz: stream.SampleRateHz,
			Channels: stream.Channels, BitRateBPS: stream.BitRateBps,
		}
	}
	return result
}

func effectiveDuration(evidence workercontracts.Evidence) *int64 {
	if evidence.Format.DurationMS != nil && *evidence.Format.DurationMS > 0 {
		return evidence.Format.DurationMS
	}
	var longest int64
	for _, stream := range evidence.Streams {
		if stream.DurationMS != nil && *stream.DurationMS > longest {
			longest = *stream.DurationMS
		}
	}
	if longest == 0 {
		return nil
	}
	return &longest
}

func queueMessages(queue lidarr.QueueRecord) []string {
	result := make([]string, 0)
	for _, status := range queue.StatusMessages {
		if title := strings.TrimSpace(status.Title); title != "" {
			result = append(result, title)
		}
		for _, message := range status.Messages {
			if message = strings.TrimSpace(message); message != "" {
				result = append(result, message)
			}
		}
	}
	if message := strings.TrimSpace(queue.ErrorMessage); message != "" {
		result = append(result, message)
	}
	return normalizedTextList(result, maximumQueueMessages)
}

func normalizedTextList(values []string, maximum int) []string {
	result := make([]string, 0, min(len(values), maximum))
	seen := make(map[string]struct{}, len(values))
	for _, value := range values {
		value = strings.TrimSpace(value)
		if value == "" {
			continue
		}
		if _, duplicate := seen[value]; duplicate {
			continue
		}
		seen[value] = struct{}{}
		result = append(result, value)
	}
	sort.Strings(result)
	if len(result) > maximum {
		result = result[:maximum]
	}
	return result
}

func normalizedPositiveInt64List(values []int64, maximum int) []int64 {
	result := make([]int64, 0, min(len(values), maximum))
	seen := make(map[int64]struct{}, len(values))
	for _, value := range values {
		if value <= 0 {
			continue
		}
		if _, duplicate := seen[value]; duplicate {
			continue
		}
		seen[value] = struct{}{}
		result = append(result, value)
		if len(result) == maximum {
			break
		}
	}
	return result
}

func normalizedPositiveIntList(values []int, maximum int) []int {
	result := make([]int, 0, min(len(values), maximum))
	seen := make(map[int]struct{}, len(values))
	for _, value := range values {
		if value <= 0 {
			continue
		}
		if _, duplicate := seen[value]; duplicate {
			continue
		}
		seen[value] = struct{}{}
		result = append(result, value)
		if len(result) == maximum {
			break
		}
	}
	return result
}

func opaqueDownloadRef(downloadID string) string {
	return stableID("download", downloadID)
}

func directoryWorkspaceID(queueID int64, sourcePath string) string {
	return stableID("workspace", fmt.Sprintf("v2\x00directory\x00%d\x00%s", queueID, sourcePath))
}

func stableID(kind, value string) string {
	digest := sha256.Sum256([]byte(value))
	return kind + ":" + hex.EncodeToString(digest[:])
}

func pointer[T any](value T) *T { return &value }

func optionalText(value string) *string {
	value = strings.TrimSpace(value)
	if value == "" {
		return nil
	}
	return &value
}
