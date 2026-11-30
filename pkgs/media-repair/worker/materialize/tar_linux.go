package materialize

import (
	"archive/tar"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
)

func extractCompressedTar(ctx context.Context, archive *os.File, w workspace) ([]Artifact, error) {
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	decoder := exec.CommandContext(ctx, "bsdcat")
	decoder.Stdin = archive
	reader, err := decoder.StdoutPipe()
	if err != nil {
		return nil, err
	}
	if err := decoder.Start(); err != nil {
		return nil, err
	}
	artifacts, extractErr := readCompressedTar(ctx, reader, w)
	if extractErr != nil {
		cancel()
	}
	if err := errors.Join(extractErr, decoder.Wait()); err != nil {
		return nil, err
	}
	return artifacts, nil
}

func readCompressedTar(ctx context.Context, reader io.Reader, w workspace) ([]Artifact, error) {
	// Count the whole expanded stream, including tar headers and padding.
	expanded := &io.LimitedReader{R: reader, N: maximumTotalBytes + 1}
	artifacts, err := extractTar(ctx, expanded, w)
	if err != nil {
		return nil, err
	}
	// Tar can finish before the decoder. Consume any remaining tar padding
	// before waiting for the decoder's exit status.
	var padding [32 * 1024]byte
	for {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		n, err := expanded.Read(padding[:])
		if expanded.N == 0 {
			return nil, fmt.Errorf("archive expansion exceeds limits")
		}
		for _, b := range padding[:n] {
			if b != 0 {
				return nil, fmt.Errorf("unexpected data after tar")
			}
		}
		if err == io.EOF {
			return artifacts, nil
		}
		if err != nil {
			return nil, err
		}
	}
}

func extractTar(
	ctx context.Context,
	archive io.Reader,
	w workspace,
) ([]Artifact, error) {
	reader := tar.NewReader(archive)
	entries := 0
	var totalBytes int64
	seen := make(map[string]struct{})
	artifacts := make([]Artifact, 0)
	for {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		header, err := reader.Next()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			return nil, fmt.Errorf("read tar: %w", err)
		}
		entries++
		if entries > maximumEntries {
			return nil, fmt.Errorf("archive contains too many entries")
		}
		name, err := safeArchiveName(header.Name, header.Typeflag == tar.TypeDir)
		if err != nil {
			return nil, err
		}
		if _, duplicate := seen[name]; duplicate {
			return nil, fmt.Errorf("archive repeats path %q", name)
		}
		seen[name] = struct{}{}
		switch header.Typeflag {
		case tar.TypeDir:
			if err := ensureWorkspaceDirectory(
				filepath.Join(w.partial, filepath.FromSlash(name)),
				w.group,
			); err != nil {
				return nil, err
			}
		case tar.TypeReg, tar.TypeRegA:
			if header.Size < 0 || header.Size > maximumFileBytes || totalBytes > maximumTotalBytes-header.Size {
				return nil, fmt.Errorf("archive expansion exceeds limits")
			}
			totalBytes += header.Size
			artifact, err := extractFile(
				reader, w.partial, w.components, name, header.Size, w.group,
			)
			if err != nil {
				return nil, err
			}
			artifacts = append(artifacts, artifact)
		default:
			return nil, fmt.Errorf("archive entry %q is not a regular file or directory", name)
		}
	}
	if len(artifacts) == 0 {
		return nil, fmt.Errorf("archive contains no files")
	}
	sort.Slice(artifacts, func(left, right int) bool {
		return artifacts[left].RelativePath < artifacts[right].RelativePath
	})
	return artifacts, nil
}

func extractFile(
	reader io.Reader,
	workspacePath string,
	workspaceComponents []string,
	name string,
	size int64,
	groupID int,
) (Artifact, error) {
	destination := filepath.Join(workspacePath, filepath.FromSlash(name))
	if err := ensureWorkspaceDirectory(filepath.Dir(destination), groupID); err != nil {
		return Artifact{}, err
	}
	output, err := os.OpenFile(destination, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o640)
	if err != nil {
		return Artifact{}, err
	}
	hash := sha256.New()
	written, copyErr := io.CopyN(io.MultiWriter(output, hash), reader, size)
	closeErr := output.Close()
	if copyErr != nil || closeErr != nil || written != size {
		return Artifact{}, errors.Join(copyErr, closeErr, fmt.Errorf("short archive member"))
	}
	if err := os.Chmod(destination, 0o640); err != nil {
		return Artifact{}, err
	}
	if err := os.Chown(destination, -1, groupID); err != nil {
		return Artifact{}, err
	}
	digest := hex.EncodeToString(hash.Sum(nil))
	fingerprint := "sha256:" + digest
	components := append(append([]string(nil), workspaceComponents...), strings.Split(name, "/")...)
	return Artifact{
		ArtifactID: ArtifactID(name, fingerprint), PathComponents: components,
		RelativePath: name, SizeBytes: size, Fingerprint: fingerprint,
	}, nil
}
