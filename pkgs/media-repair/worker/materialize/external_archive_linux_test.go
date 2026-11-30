package materialize

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
)

func TestValidateArchiveListing(t *testing.T) {
	t.Parallel()
	data := []byte(`{
		"lsarFormatVersion":2,
		"lsarContents":[
			{"XADFileName":"Album/","XADIsDirectory":1},
			{"XADFileName":"Album/01.flac","XADFileSize":123}
		],
		"lsarFormatName":"RAR 5"
	}`)
	if err := validateArchiveListing(data); err != nil {
		t.Fatal(err)
	}
}

func TestValidateArchiveListingRejectsUnsafeEntries(t *testing.T) {
	t.Parallel()
	for _, test := range []struct {
		name string
		data string
		want error
	}{
		{"traversal", `{"lsarFormatVersion":2,"lsarContents":[{"XADFileName":"../01.flac","XADFileSize":1}]}`, errArchiveListing},
		{"encrypted", `{"lsarFormatVersion":2,"lsarContents":[{"XADFileName":"01.flac","XADFileSize":1,"XADIsEncrypted":true}]}`, errArchiveEncrypted},
		{"link", `{"lsarFormatVersion":2,"lsarContents":[{"XADFileName":"01.flac","XADFileSize":1,"XADIsLink":true}]}`, errArchiveListing},
		{"numeric link", `{"lsarFormatVersion":2,"lsarContents":[{"XADFileName":"01.flac","XADFileSize":1,"XADIsLink":1}]}`, errArchiveListing},
		{"numeric encryption", `{"lsarFormatVersion":2,"lsarContents":[{"XADFileName":"01.flac","XADFileSize":1,"XADIsEncrypted":1}]}`, errArchiveEncrypted},
		{"invalid flag", `{"lsarFormatVersion":2,"lsarContents":[{"XADFileName":"01.flac","XADFileSize":1,"XADIsLink":2}]}`, errArchiveListing},
	} {
		t.Run(test.name, func(t *testing.T) {
			if err := validateArchiveListing([]byte(test.data)); !errors.Is(err, test.want) {
				t.Fatalf("listing error = %v, want %v", err, test.want)
			}
		})
	}
}

type fakeArchiveExtractor struct{}

func (fakeArchiveExtractor) Extract(_ context.Context, archive *os.File, destination string) error {
	data, err := os.ReadFile(archive.Name())
	if err != nil {
		return err
	}
	directory := filepath.Join(destination, "VIDEO_TS")
	if err := os.Mkdir(directory, 0o700); err != nil {
		return err
	}
	return os.WriteFile(filepath.Join(directory, "VIDEO_TS.IFO"), data, 0o600)
}

func TestMultipleArchivesKeepSeparateTreesAndVerifySources(t *testing.T) {
	t.Parallel()
	root := t.TempDir()
	if err := os.Mkdir(filepath.Join(root, workspaceDirectory), 0o750); err != nil {
		t.Fatal(err)
	}
	request := Request{SchemaVersion: SchemaVersion, RequestID: "request:archives",
		Operation: OperationMaterializeArchives, RootID: "root:test", WorkspaceID: "workspace:archives"}
	for _, name := range []string{"one.rar", "two.iso"} {
		path := filepath.Join(root, name)
		if err := os.WriteFile(path, []byte(name), 0o600); err != nil {
			t.Fatal(err)
		}
		request.Archives = append(request.Archives, validRequest(t, path).Archives[0])
	}
	executor, err := NewExecutor(&fakeFiles{root: root}, &fakeProber{err: errors.New("no probing during extraction")}, fakeArchiveExtractor{}, nil)
	if err != nil {
		t.Fatal(err)
	}
	response := executor.Execute(t.Context(), request)
	if response.Success == nil || len(response.Success.Artifacts) != 2 {
		t.Fatalf("archive extraction failed: %+v", response)
	}
	workspace := filepath.Join(root, workspaceDirectory, "workspaces", request.WorkspaceID)
	for _, name := range []string{"one.rar", "two.iso"} {
		path := filepath.Join(workspace, name, "VIDEO_TS", "VIDEO_TS.IFO")
		if data, err := os.ReadFile(path); err != nil || string(data) != name {
			t.Fatalf("archive trees collided: %q, %v", data, err)
		}
	}
	if err := os.WriteFile(filepath.Join(root, "two.iso"), []byte("changed"), 0o600); err != nil {
		t.Fatal(err)
	}
	stale := executor.Execute(t.Context(), request)
	if stale.Failure == nil || stale.Failure.Reason != "fingerprint_mismatch" {
		t.Fatalf("changed source reused the workspace: %+v", stale)
	}
	request.Archives[1] = validRequest(t, filepath.Join(root, "two.iso")).Archives[0]
	refreshed := executor.Execute(t.Context(), request)
	if refreshed.Success == nil || refreshed.Success.SourceFingerprint == response.Success.SourceFingerprint {
		t.Fatalf("changed source was not extracted again: %+v", refreshed)
	}
	if data, err := os.ReadFile(filepath.Join(workspace, "two.iso", "VIDEO_TS", "VIDEO_TS.IFO")); err != nil || string(data) != "changed" {
		t.Fatalf("workspace still contains old source: %q, %v", data, err)
	}
}

func TestExtractRealISO(t *testing.T) {
	t.Parallel()
	xorriso, err := exec.LookPath("xorriso")
	if err != nil {
		t.Skip("xorriso is unavailable")
	}
	lsar, err := exec.LookPath("lsar")
	if err != nil {
		t.Skip("lsar is unavailable")
	}
	unar, err := exec.LookPath("unar")
	if err != nil {
		t.Skip("unar is unavailable")
	}
	root := t.TempDir()
	if err := os.Mkdir(filepath.Join(root, workspaceDirectory), 0o750); err != nil {
		t.Fatal(err)
	}
	source := t.TempDir()
	if err := os.Mkdir(filepath.Join(source, "VIDEO_TS"), 0o750); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"VIDEO_TS.IFO", "VIDEO_TS.BUP", "VTS_01_1.VOB"} {
		if err := os.WriteFile(filepath.Join(source, "VIDEO_TS", name), []byte(name), 0o640); err != nil {
			t.Fatal(err)
		}
	}
	image := filepath.Join(root, "disc.iso")
	command := exec.CommandContext(t.Context(), xorriso, "-as", "mkisofs", "-quiet", "-o", image, source)
	if output, err := command.CombinedOutput(); err != nil {
		t.Fatalf("create ISO: %v\n%s", err, output)
	}
	extractor, err := NewArchiveExtractor(lsar, unar)
	if err != nil {
		t.Fatal(err)
	}
	executor, err := NewExecutor(&fakeFiles{root: root}, &fakeProber{err: errors.New("do not probe archive members")}, extractor, nil)
	if err != nil {
		t.Fatal(err)
	}
	response := executor.Execute(t.Context(), validRequest(t, image))
	if response.Success == nil || len(response.Success.Artifacts) != 3 {
		t.Fatalf("ISO extraction failed: %+v", response.Failure)
	}
	for _, artifact := range response.Success.Artifacts {
		path := filepath.Join(append([]string{root}, artifact.PathComponents...)...)
		if data, err := os.ReadFile(path); err != nil || string(data) != filepath.Base(path) {
			t.Fatalf("ISO member changed: %q, %v", data, err)
		}
	}
}
