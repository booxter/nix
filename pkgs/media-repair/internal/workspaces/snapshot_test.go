package workspaces

import (
	"context"
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestRecoveryVerifiesWorkspaceContentsAndPaths(t *testing.T) {
	for _, change := range []string{"none", "contents", "size", "file symlink", "directory symlink", "writable file", "writable root", "escape"} {
		t.Run(change, func(t *testing.T) {
			t.Parallel()
			snapshot := workspaceFixture(t)
			path := filepath.Join(snapshot.Root, "Disc", "track.flac")
			var err error
			switch change {
			case "contents":
				err = os.WriteFile(path, []byte("DATA"), 0o600)
			case "size":
				err = os.WriteFile(path, []byte("longer data"), 0o600)
			case "file symlink":
				target := filepath.Join(t.TempDir(), "track.flac")
				if err := os.Rename(path, target); err != nil {
					t.Fatal(err)
				}
				err = os.Symlink(target, path)
			case "directory symlink":
				target := filepath.Join(t.TempDir(), "Disc")
				directory := filepath.Dir(path)
				if err := os.Rename(directory, target); err != nil {
					t.Fatal(err)
				}
				err = os.Symlink(target, directory)
			case "writable file":
				err = os.Chmod(path, 0o660)
			case "writable root":
				err = os.Chmod(snapshot.Root, 0o770)
			case "escape":
				snapshot.Files[0].RelativePath = "../track.flac"
			}
			if err != nil {
				t.Fatal(err)
			}
			err = snapshot.Verify(t.Context())
			if change == "none" {
				if err != nil {
					t.Fatal(err)
				}
			} else if err == nil {
				t.Fatal("unsafe or changed workspace was accepted")
			}
			if change == "contents" && !strings.Contains(err.Error(), "changed contents") {
				t.Fatalf("same-size edit was not detected: %v", err)
			}
		})
	}
}

func TestWorkspaceVerificationHonorsCancellation(t *testing.T) {
	snapshot := workspaceFixture(t)
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	if err := snapshot.Verify(ctx); err != context.Canceled {
		t.Fatalf("expected cancellation, got %v", err)
	}
}

func workspaceFixture(t *testing.T) Snapshot {
	t.Helper()
	root := t.TempDir()
	if err := os.Mkdir(filepath.Join(root, "Disc"), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "Disc", "track.flac"), []byte("data"), 0o600); err != nil {
		t.Fatal(err)
	}
	return Snapshot{Root: root, Files: []File{{
		ID: "artifact:one", RelativePath: "Disc/track.flac", SizeBytes: 4,
		Fingerprint: fmt.Sprintf("sha256:%x", sha256.Sum256([]byte("data"))),
	}}}
}
