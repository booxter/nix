package workerclient

import (
	"context"
	"fmt"

	"github.com/booxter/nix-config/media-repair/internal/fileidentity"
	"github.com/booxter/nix-config/media-repair/worker/materialize"
)

type ArchiveInput struct {
	Path     string
	Snapshot fileidentity.Snapshot
}

func (client *Client) MaterializeArchives(ctx context.Context, archives []ArchiveInput, workspaceID string) (materialize.Success, error) {
	if !client.configured() {
		return materialize.Success{}, fmt.Errorf("worker client is not configured")
	}
	request := materialize.Request{
		SchemaVersion: materialize.SchemaVersion, RequestID: client.nextID(),
		Operation: materialize.OperationMaterializeArchives, WorkspaceID: workspaceID,
	}
	for _, archive := range archives {
		rootID, components, err := client.resolve(archive.Path)
		if err != nil {
			return materialize.Success{}, err
		}
		if request.RootID != "" && request.RootID != rootID {
			return materialize.Success{}, fmt.Errorf("archives belong to different download roots")
		}
		request.RootID = rootID
		request.Archives = append(request.Archives, materialize.ArchiveSource{
			PathComponents: components, Fingerprint: archive.Snapshot.StrictFingerprint(),
		})
	}
	return client.postMaterialization(ctx, "/v1/materialize/archives", request)
}

func (client *Client) MaterializeDirectoryAudio(ctx context.Context, directoryPath, workspaceID string, selectedFiles []string) (materialize.Success, error) {
	if !client.configured() {
		return materialize.Success{}, fmt.Errorf("worker client is not configured")
	}
	rootID, components, err := client.resolve(directoryPath)
	if err != nil {
		return materialize.Success{}, err
	}
	return client.postMaterialization(ctx, "/v1/materialize/directory-audio", materialize.Request{
		SchemaVersion: materialize.SchemaVersion, RequestID: client.nextID(),
		Operation: materialize.OperationMaterializeDirectory, RootID: rootID,
		SourceComponents: components, WorkspaceID: workspaceID, SelectedFiles: selectedFiles,
	})
}

func (client *Client) postMaterialization(ctx context.Context, endpoint string, request materialize.Request) (materialize.Success, error) {
	if !client.configured() {
		return materialize.Success{}, fmt.Errorf("worker client is not configured")
	}
	payload, err := materialize.EncodeRequest(request)
	if err != nil {
		return materialize.Success{}, fmt.Errorf("construct worker materialization request: %w", err)
	}
	data, err := client.postWithTimeout(ctx, endpoint, payload, materialize.MaxResponseBytes, client.stageTimeout)
	if err != nil {
		return materialize.Success{}, err
	}
	response, err := materialize.DecodeResponse(data)
	if err != nil {
		return materialize.Success{}, &Failure{Kind: FailureInvalidResponse, cause: err}
	}
	if response.Success != nil && response.Success.RequestID == request.RequestID &&
		response.Success.Operation == request.Operation && response.Success.RootID == request.RootID {
		return *response.Success, nil
	}
	if response.Failure != nil && response.Failure.RequestID == request.RequestID &&
		response.Failure.Operation == request.Operation {
		return materialize.Success{}, &materialize.Rejection{Reason: response.Failure.Reason}
	}
	return materialize.Success{}, &Failure{Kind: FailureInvalidResponse}
}
