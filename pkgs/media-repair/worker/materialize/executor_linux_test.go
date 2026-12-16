package materialize

import (
	"archive/tar"
	"context"
	"errors"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"testing"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/fileidentity"
	"github.com/booxter/nix-config/media-repair/worker/mediafile"
	"golang.org/x/sys/unix"
)

type fakeFiles struct {
	root    string
	archive string
}

func (files *fakeFiles) Open(_ string, components []string, _ string) (*os.File, error) {
	if files.archive != "" {
		return os.Open(files.archive)
	}
	return os.Open(filepath.Join(append([]string{files.root}, components...)...))
}

func TestMaterializeDirectoryAudio(t *testing.T) {
	t.Parallel()
	root := t.TempDir()
	if err := os.Mkdir(filepath.Join(root, workspaceDirectory), 0o750); err != nil {
		t.Fatal(err)
	}
	source := filepath.Join(root, "Artist", "Album")
	if err := os.MkdirAll(filepath.Join(source, "Disc 1"), 0o750); err != nil {
		t.Fatal(err)
	}
	for name, contents := range map[string]string{
		"02.flac":              "second",
		"Disc 1/01.flac":       "first",
		"cover.jpg":            "cover",
		"[private] \\junk.txt": "ignored",
	} {
		if err := os.WriteFile(filepath.Join(source, name), []byte(contents), 0o640); err != nil {
			t.Fatal(err)
		}
	}
	files := &fakeFiles{root: root}
	prober := &fakeProber{}
	executor, err := NewExecutor(files, prober, nil, nil)
	if err != nil {
		t.Fatal(err)
	}
	request := Request{
		SchemaVersion: SchemaVersion, RequestID: "request:directory",
		Operation: OperationMaterializeDirectory, RootID: "root:test",
		SourceComponents: []string{"Artist", "Album"}, WorkspaceID: "workspace:directory",
	}
	response := executor.ExecuteDirectory(context.Background(), request)
	if response.Success == nil || response.Failure != nil {
		t.Fatalf("response = %#v, failure = %#v", response, response.Failure)
	}
	if response.Success.SourceFingerprint == "" || len(response.Success.Artifacts) != 2 ||
		response.Success.Artifacts[0].RelativePath != "02.flac" ||
		response.Success.Artifacts[1].RelativePath != "Disc 1/01.flac" {
		t.Fatalf("success = %#v", response.Success)
	}
	workspace := filepath.Join(root, workspaceDirectory, "workspaces", "workspace:directory")
	for relative, expected := range map[string]string{"02.flac": "second", "Disc 1/01.flac": "first"} {
		data, err := os.ReadFile(filepath.Join(workspace, relative))
		if err != nil || string(data) != expected {
			t.Fatalf("contents for %s = %q, error = %v", relative, data, err)
		}
	}
	retry := request
	retry.RequestID = "request:retry"
	prober.err = errors.New("probe unavailable")
	retried := executor.ExecuteDirectory(context.Background(), retry)
	if retried.Success == nil || retried.Success.RequestID != retry.RequestID {
		t.Fatalf("retried response = %#v", retried)
	}
	prober.err = nil
	if err := os.WriteFile(filepath.Join(source, "03.flac"), []byte("third"), 0o640); err != nil {
		t.Fatal(err)
	}
	changed := request
	changed.RequestID = "request:changed"
	changedResponse := executor.ExecuteDirectory(context.Background(), changed)
	if changedResponse.Success == nil || len(changedResponse.Success.Artifacts) != 3 ||
		changedResponse.Success.SourceFingerprint == response.Success.SourceFingerprint {
		t.Fatalf("changed response = %#v", changedResponse)
	}

	selected := request
	selected.SelectedFiles = []string{"Disc 1/01.flac"}
	selectedResponse := executor.ExecuteDirectory(t.Context(), selected)
	if selectedResponse.Success == nil || len(selectedResponse.Success.Artifacts) != 1 ||
		selectedResponse.Success.Artifacts[0].RelativePath != "Disc 1/01.flac" {
		t.Fatalf("unselected tracks entered the workspace: %#v", selectedResponse)
	}
	if _, err := os.Stat(filepath.Join(workspace, "02.flac")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("unselected file remains published: %v", err)
	}
	if err := os.Remove(filepath.Join(source, "Disc 1/01.flac")); err != nil {
		t.Fatal(err)
	}
	missing := executor.ExecuteDirectory(t.Context(), selected)
	if missing.Failure == nil || missing.Failure.Reason != "source_changed" {
		t.Fatalf("missing selected file reused cached output: %#v", missing)
	}
}

func TestMaterializeWavPackTracks(t *testing.T) {
	t.Parallel()
	root := t.TempDir()
	for _, name := range []string{workspaceDirectory, "Album"} {
		if err := os.Mkdir(filepath.Join(root, name), 0o750); err != nil {
			t.Fatal(err)
		}
	}
	source := filepath.Join(root, "Album", "01.wv.wvp")
	cmd := exec.CommandContext(t.Context(), cueToolPath(t, "ffmpeg"),
		"-v", "error", "-f", "lavfi", "-i", "sine=duration=1", "-f", "wv", source)
	if output, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("create WavPack track: %v: %s", err, output)
	}
	if err := os.Link(source, filepath.Join(root, "Album", "02.WVP")); err != nil {
		t.Fatal(err)
	}

	executor, _ := cueImageExecutor(t, root)
	request := Request{
		SchemaVersion: SchemaVersion, RequestID: "request:wavpack",
		Operation: OperationMaterializeDirectory, RootID: "root:test",
		SourceComponents: []string{"Album"}, WorkspaceID: "workspace:wavpack",
	}
	result := executor.ExecuteDirectory(t.Context(), request)
	if result.Success == nil || len(result.Success.Artifacts) != 2 {
		t.Fatalf("staging WavPack tracks: %+v", result.Failure)
	}
	for i, name := range []string{"01.wv", "02.wv"} {
		track := result.Success.Artifacts[i]
		if track.RelativePath != name {
			t.Fatalf("staged %q, want %q", track.RelativePath, name)
		}
	}

	if err := os.Link(source, filepath.Join(root, "Album", "01.wv")); err != nil {
		t.Fatal(err)
	}
	if result := executor.ExecuteDirectory(t.Context(), request); result.Failure == nil {
		t.Fatal("published two tracks under the same name")
	}
}

func TestDirectoryFailuresCleanWorkspace(t *testing.T) {
	t.Parallel()
	for _, reason := range []string{"directory_contains_symlink", "probe_failed", "source_changed"} {
		t.Run(reason, func(t *testing.T) {
			root := t.TempDir()
			if err := os.Mkdir(filepath.Join(root, workspaceDirectory), 0o750); err != nil {
				t.Fatal(err)
			}
			source := filepath.Join(root, "Album")
			if err := os.Mkdir(source, 0o750); err != nil {
				t.Fatal(err)
			}
			track := filepath.Join(source, "track.flac")
			prober := &fakeProber{}
			if reason == "directory_contains_symlink" {
				if err := os.Symlink("elsewhere.flac", track); err != nil {
					t.Fatal(err)
				}
			} else if err := os.WriteFile(track, []byte("audio"), 0o640); err != nil {
				t.Fatal(err)
			}
			if reason == "probe_failed" {
				prober.err = errors.New("probe failed")
			}
			if reason == "source_changed" {
				prober.onProbe = func() {
					replacement := track + ".replacement"
					if err := os.WriteFile(replacement, []byte("other"), 0o640); err != nil {
						t.Fatal(err)
					}
					if err := os.Rename(replacement, track); err != nil {
						t.Fatal(err)
					}
				}
			}
			executor, err := NewExecutor(&fakeFiles{root: root}, prober, nil, nil)
			if err != nil {
				t.Fatal(err)
			}
			response := executor.ExecuteDirectory(context.Background(), Request{
				SchemaVersion: SchemaVersion, RequestID: "request:directory",
				Operation: OperationMaterializeDirectory, RootID: "root:test",
				SourceComponents: []string{"Album"}, WorkspaceID: "workspace:directory",
			})
			if response.Failure == nil || response.Failure.Reason != reason {
				t.Fatalf("response = %#v", response)
			}
			entries, err := os.ReadDir(filepath.Join(root, workspaceDirectory, "workspaces"))
			if err != nil && !errors.Is(err, os.ErrNotExist) {
				t.Fatal(err)
			}
			if len(entries) != 0 {
				t.Fatalf("failed workspace left entries: %v", entries)
			}
		})
	}
}

func TestDirectoryFingerprintIgnoresFilesystemDevice(t *testing.T) {
	t.Parallel()

	files := []directoryFile{{
		relative: "01.flac",
		snapshot: fileidentity.Snapshot{Device: 1, Inode: 2, SizeBytes: 3, MTimeNS: 4},
	}}
	before := directoryFingerprint(files)
	files[0].snapshot.Device++
	if after := directoryFingerprint(files); after != before {
		t.Fatalf("fingerprint changed from %q to %q", before, after)
	}
	files[0].snapshot.MTimeNS++
	if after := directoryFingerprint(files); after == before {
		t.Fatalf("changed file retained fingerprint %q", after)
	}
}

func (files *fakeFiles) OpenDirectory(_ string, components []string) (*os.File, error) {
	directory, err := os.Open(filepath.Join(append([]string{files.root}, components...)...))
	if err != nil {
		return nil, err
	}
	defer directory.Close()
	fd, err := unix.Dup(int(directory.Fd()))
	if err != nil {
		return nil, err
	}
	return os.NewFile(uintptr(fd), "opaque-directory"), nil
}

func (files *fakeFiles) Path(_ string) (string, error) {
	return files.root, nil
}

func (files *fakeFiles) Verify(file *os.File, fingerprint string) error {
	return (&mediafile.RootSet{}).Verify(file, fingerprint)
}

type fakeProber struct {
	err     error
	onProbe func()
}

func (prober *fakeProber) Probe(_ context.Context, _ string) (controller.ProbeEvidence, error) {
	if prober.onProbe != nil {
		prober.onProbe()
	}
	return controller.ProbeEvidence{}, prober.err
}

func TestMaterializeTarPreservesTreeAndReusesVerifiedWorkspace(t *testing.T) {
	t.Parallel()
	root := t.TempDir()
	if err := os.Mkdir(filepath.Join(root, workspaceDirectory), 0o750); err != nil {
		t.Fatal(err)
	}
	archive := filepath.Join(root, "release.tar")
	writeTar(t, archive, []tarEntry{
		{name: "release/", typeflag: tar.TypeDir},
		{name: "release/cover.jpg", body: "cover"},
		{name: "release/02.flac", body: "second"},
		{name: "release/01.flac", body: "first"},
	})
	files := &fakeFiles{root: root, archive: archive}
	prober := &fakeProber{}
	executor, err := NewExecutor(files, prober, nil, nil)
	if err != nil {
		t.Fatal(err)
	}
	response := executor.Execute(context.Background(), validRequest(t, archive))
	if response.Success == nil || response.Failure != nil {
		t.Fatalf("response = %#v, failure = %#v", response, response.Failure)
	}
	retry := validRequest(t, archive)
	retry.RequestID = "request:retry"
	prober.err = errors.New("probe unavailable")
	retried := executor.Execute(context.Background(), retry)
	if retried.Success == nil || retried.Success.RequestID != retry.RequestID || retried.Failure != nil ||
		retried.Success.SourceFingerprint != response.Success.SourceFingerprint {
		t.Fatalf("retried response = %#v, failure = %#v", retried, retried.Failure)
	}
	prober.err = nil
	if len(response.Success.Artifacts) != 3 {
		t.Fatalf("response = %#v", response)
	}
	if response.Success.Artifacts[0].RelativePath != "release.tar/release/01.flac" ||
		response.Success.Artifacts[1].RelativePath != "release.tar/release/02.flac" ||
		response.Success.Artifacts[2].RelativePath != "release.tar/release/cover.jpg" {
		t.Fatalf("artifacts = %#v", response.Success.Artifacts)
	}
	workspace := filepath.Join(root, workspaceDirectory, "workspaces", "workspace:test")
	for relative, expected := range map[string]string{"release/01.flac": "first", "release/02.flac": "second"} {
		data, err := os.ReadFile(filepath.Join(workspace, "release.tar", relative))
		if err != nil || string(data) != expected {
			t.Fatalf("contents for %s = %q, error = %v", relative, data, err)
		}
		info, err := os.Stat(filepath.Join(workspace, "release.tar", relative))
		if err != nil {
			t.Fatal(err)
		}
		if info.Mode().Perm() != 0o640 {
			t.Fatalf("mode for %s = %o", relative, info.Mode().Perm())
		}
	}
	// A same-size edit must trigger extraction rather than reuse stale files.
	track := filepath.Join(workspace, "release.tar", "release", "01.flac")
	if err := os.WriteFile(track, []byte("other"), 0o640); err != nil {
		t.Fatal(err)
	}
	if repaired := executor.Execute(t.Context(), retry); repaired.Success == nil {
		t.Fatalf("corrupt workspace was not rebuilt: %+v", repaired.Failure)
	}
	if data, err := os.ReadFile(track); err != nil || string(data) != "first" {
		t.Fatalf("corrupt file remains: %q, %v", data, err)
	}
}

func TestMaterializeCompressedTar(t *testing.T) {
	t.Parallel()
	bsdtar, err := exec.LookPath("bsdtar")
	if err != nil {
		t.Skip("libarchive tools are unavailable")
	}
	source := t.TempDir()
	if err := os.WriteFile(filepath.Join(source, "track.oga"), []byte("track data"), 0o600); err != nil {
		t.Fatal(err)
	}
	for _, format := range []struct{ name, flag string }{
		{"album.tgz", "--gzip"}, {"album.tar.bz2", "--bzip2"},
		{"album.txz", "--xz"}, {"album.tar.zst", "--zstd"},
	} {
		t.Run(format.name, func(t *testing.T) {
			root := t.TempDir()
			if err := os.Mkdir(filepath.Join(root, workspaceDirectory), 0o750); err != nil {
				t.Fatal(err)
			}
			archive := filepath.Join(root, format.name)
			cmd := exec.CommandContext(t.Context(), bsdtar, "-c", format.flag, "-f", archive, "-C", source, "track.oga")
			if output, err := cmd.CombinedOutput(); err != nil {
				t.Fatalf("create archive: %v: %s", err, output)
			}
			executor, err := NewExecutor(&fakeFiles{root: root}, &fakeProber{}, nil, nil)
			if err != nil {
				t.Fatal(err)
			}
			result := executor.Execute(t.Context(), validRequest(t, archive))
			if result.Success == nil || len(result.Success.Artifacts) != 1 {
				t.Fatalf("unexpected archive result: %+v", result)
			}
			member := result.Success.Artifacts[0]
			if member.RelativePath != format.name+"/track.oga" {
				t.Fatalf("unexpected member: %s", member.RelativePath)
			}
			data, err := os.ReadFile(filepath.Join(append([]string{root}, member.PathComponents...)...))
			if err != nil || string(data) != "track data" {
				t.Fatalf("extracted track: %q, %v", data, err)
			}
		})
	}
}

func TestMaterializeTarPreservesDiscNavigationWithoutProbing(t *testing.T) {
	t.Parallel()
	root := t.TempDir()
	if err := os.Mkdir(filepath.Join(root, workspaceDirectory), 0o750); err != nil {
		t.Fatal(err)
	}
	archive := filepath.Join(root, "release.tar")
	writeTar(t, archive, []tarEntry{
		{name: "VIDEO_TS/VIDEO_TS.IFO", body: "navigation"},
		{name: "VIDEO_TS/VTS_01_1.VOB", body: "video"},
	})
	prober := &fakeProber{err: errors.New("extraction must not probe media")}
	executor, err := NewExecutor(&fakeFiles{root: root, archive: archive}, prober, nil, nil)
	if err != nil {
		t.Fatal(err)
	}
	request := validRequest(t, archive)
	request.WorkspaceID = "workspace:video"
	response := executor.Execute(context.Background(), request)
	if response.Success == nil || response.Failure != nil ||
		len(response.Success.Artifacts) != 2 ||
		response.Success.Artifacts[0].RelativePath != "release.tar/VIDEO_TS/VIDEO_TS.IFO" ||
		response.Success.Artifacts[1].RelativePath != "release.tar/VIDEO_TS/VTS_01_1.VOB" {
		t.Fatalf("response = %#v, failure = %#v", response, response.Failure)
	}
}

func TestMaterializeRejectsUnsafeArchiveEntries(t *testing.T) {
	t.Parallel()
	for name, entry := range map[string]tarEntry{
		"link":      {name: "track.flac", typeflag: tar.TypeSymlink},
		"traversal": {name: "../track.flac", body: "audio"},
		"absolute":  {name: "/track.flac", body: "audio"},
	} {
		t.Run(name, func(t *testing.T) {
			root := t.TempDir()
			if err := os.Mkdir(filepath.Join(root, workspaceDirectory), 0o750); err != nil {
				t.Fatal(err)
			}
			archive := filepath.Join(root, "release.tar")
			writeTar(t, archive, []tarEntry{entry})
			executor, err := NewExecutor(
				&fakeFiles{root: root, archive: archive},
				&fakeProber{},
				nil,
				nil,
			)
			if err != nil {
				t.Fatal(err)
			}
			response := executor.Execute(context.Background(), validRequest(t, archive))
			if response.Failure == nil || response.Failure.Reason != "invalid_archive" {
				t.Fatalf("response = %#v, failure = %#v", response, response.Failure)
			}
		})
	}
}

type tarEntry struct {
	name     string
	body     string
	typeflag byte
}

func writeTar(t *testing.T, path string, entries []tarEntry) {
	t.Helper()
	output, err := os.Create(path)
	if err != nil {
		t.Fatal(err)
	}
	writer := tar.NewWriter(output)
	for _, entry := range entries {
		typeflag := entry.typeflag
		if typeflag == 0 {
			typeflag = tar.TypeReg
		}
		if err := writer.WriteHeader(&tar.Header{
			Name: entry.name, Mode: 0o644, Size: int64(len(entry.body)), Typeflag: typeflag,
		}); err != nil {
			t.Fatal(err)
		}
		if _, err := io.WriteString(writer, entry.body); err != nil {
			t.Fatal(err)
		}
	}
	if err := writer.Close(); err != nil {
		t.Fatal(err)
	}
	if err := output.Close(); err != nil {
		t.Fatal(err)
	}
}

func validRequest(t *testing.T, archive string) Request {
	t.Helper()
	info, err := os.Stat(archive)
	if err != nil {
		t.Fatal(err)
	}
	snapshot, err := fileidentity.FromFileInfo(info)
	if err != nil {
		t.Fatal(err)
	}
	return Request{
		SchemaVersion: SchemaVersion,
		RequestID:     "request:test",
		Operation:     OperationMaterializeArchives,
		RootID:        "root:test",
		Archives:      []ArchiveSource{{PathComponents: []string{filepath.Base(archive)}, Fingerprint: snapshot.StrictFingerprint()}},
		WorkspaceID:   "workspace:test",
	}
}
