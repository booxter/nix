package workspaces

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"syscall"

	"github.com/booxter/nix-config/media-repair/internal/fileidentity"
)

type File struct {
	ID           string
	RelativePath string
	SizeBytes    int64
	Fingerprint  string
}

// Snapshot describes published files independently of the application that
// imports them. Recovery verifies contents, not just cached sizes or probes.
type Snapshot struct {
	Root  string
	Files []File
}

func (snapshot Snapshot) Verify(ctx context.Context) error {
	if !filepath.IsAbs(snapshot.Root) || filepath.Clean(snapshot.Root) != snapshot.Root {
		return fmt.Errorf("invalid stored workspace path")
	}
	info, owner, err := immutableEntry(snapshot.Root, true, 0, false)
	if err != nil {
		return fmt.Errorf("inspect stored workspace: %w", err)
	}
	root, err := os.OpenRoot(snapshot.Root)
	if err != nil {
		return err
	}
	defer root.Close()
	opened, err := root.Stat(".")
	if err != nil || !os.SameFile(info, opened) {
		return fmt.Errorf("workspace changed while opening")
	}
	if len(snapshot.Files) == 0 {
		return fmt.Errorf("stored workspace has no files")
	}
	for _, file := range snapshot.Files {
		if err := verifyFile(ctx, root, snapshot.Root, file, owner); err != nil {
			return err
		}
	}
	return ctx.Err()
}

func verifyFile(ctx context.Context, root *os.Root, workspaceRoot string, expected File, owner uint32) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	relative := filepath.FromSlash(expected.RelativePath)
	if relative == "." || !filepath.IsLocal(relative) || filepath.Clean(relative) != relative {
		return fmt.Errorf("stored workspace file %q has an unsafe path", expected.ID)
	}
	components := strings.Split(relative, string(filepath.Separator))
	current := workspaceRoot
	for _, component := range components[:len(components)-1] {
		current = filepath.Join(current, component)
		if _, _, err := immutableEntry(current, true, owner, true); err != nil {
			return fmt.Errorf("inspect stored workspace directory: %w", err)
		}
	}
	info, _, err := immutableEntry(filepath.Join(workspaceRoot, relative), false, owner, true)
	if err != nil {
		return fmt.Errorf("inspect stored workspace file %q: %w", expected.ID, err)
	}
	if info.Size() != expected.SizeBytes {
		return fmt.Errorf("stored workspace file %q changed size", expected.ID)
	}
	file, err := root.Open(relative)
	if err != nil {
		return err
	}
	defer file.Close()
	opened, err := file.Stat()
	if err != nil || !os.SameFile(info, opened) {
		return fmt.Errorf("stored workspace file %q changed while opening", expected.ID)
	}
	before, err := fileidentity.FromFileInfo(opened)
	if err != nil {
		return err
	}
	hash := sha256.New()
	if _, err := io.Copy(hash, contextReader{ctx: ctx, reader: file}); err != nil {
		return fmt.Errorf("hash stored workspace file %q: %w", expected.ID, err)
	}
	final, err := file.Stat()
	if err != nil {
		return err
	}
	after, err := fileidentity.FromFileInfo(final)
	if err != nil || before != after || fmt.Sprintf("sha256:%x", hash.Sum(nil)) != expected.Fingerprint {
		return fmt.Errorf("stored workspace file %q changed contents", expected.ID)
	}
	return nil
}

func immutableEntry(path string, directory bool, wantedOwner uint32, checkOwner bool) (os.FileInfo, uint32, error) {
	info, err := os.Lstat(path)
	if err != nil {
		return nil, 0, err
	}
	if info.Mode()&os.ModeSymlink != 0 || directory != info.IsDir() ||
		(!directory && !info.Mode().IsRegular()) || info.Mode().Perm()&0o022 != 0 {
		return nil, 0, fmt.Errorf("%s is not an immutable workspace entry", path)
	}
	status, ok := info.Sys().(*syscall.Stat_t)
	if !ok {
		return nil, 0, fmt.Errorf("%s has unsupported ownership metadata", path)
	}
	if checkOwner && status.Uid != wantedOwner {
		return nil, 0, fmt.Errorf("%s changed owner", path)
	}
	return info, status.Uid, nil
}

type contextReader struct {
	ctx    context.Context
	reader io.Reader
}

func (reader contextReader) Read(data []byte) (int, error) {
	if err := reader.ctx.Err(); err != nil {
		return 0, err
	}
	return reader.reader.Read(data)
}

// SourceMissing distinguishes disappearance from permissions or damaged inputs.
// Only disappearance permits recovery from a previously published workspace.
func SourceMissing(path string) (bool, error) {
	_, err := os.Lstat(path)
	if errors.Is(err, os.ErrNotExist) {
		return true, nil
	}
	return false, err
}
