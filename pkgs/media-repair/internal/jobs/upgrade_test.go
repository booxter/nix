package jobs

import (
	"errors"
	"path/filepath"
	"testing"

	"github.com/go-gormigrate/gormigrate/v2"
	"gorm.io/driver/sqlite"
	"gorm.io/gorm"
)

func unversionedStore(t *testing.T, path string) *Store {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(path))
	if err != nil {
		t.Fatal(err)
	}
	store := &Store{db: db, project: testInputs}
	t.Cleanup(func() {
		if err := store.Close(); err != nil {
			t.Error(err)
		}
	})
	if err := createJobSchema(db); err != nil {
		t.Fatal(err)
	}
	return store
}

func TestReopenLeavesNewJobsAlone(t *testing.T) {
	path := filepath.Join(t.TempDir(), "jobs.db")
	store := openStore(t, path)
	job := Job{Service: Radarr, CollectionError: "incomplete_download"}
	if err := store.db.Create(&job).Error; err != nil {
		t.Fatal(err)
	}
	if err := store.Close(); err != nil {
		t.Fatal(err)
	}
	reopened := openStore(t, path)
	got, err := reopened.Get(t.Context(), job.ID)
	if err != nil || got.CollectionOutcome != "" {
		t.Fatalf("history upgrade ran again: %+v, %v", got, err)
	}
}

func TestOpenRejectsUnknownMigrations(t *testing.T) {
	path := filepath.Join(t.TempDir(), "jobs.db")
	store := openStore(t, path)
	future := &gormigrate.Migration{
		ID: "future_schema",
		Migrate: func(tx *gorm.DB) error {
			return tx.Exec("ALTER TABLE jobs ADD COLUMN future_field TEXT").Error
		},
	}
	if err := gormigrate.New(store.db, gormigrate.DefaultOptions, []*gormigrate.Migration{future}).Migrate(); err != nil {
		t.Fatal(err)
	}
	if err := store.Close(); err != nil {
		t.Fatal(err)
	}

	if _, err := Open(path, testInputs); !errors.Is(err, gormigrate.ErrUnknownPastMigration) {
		t.Fatalf("opening a newer database: %v", err)
	}
}

func TestFailedUpgradeRollsBackAndCanRetry(t *testing.T) {
	path := filepath.Join(t.TempDir(), "jobs.db")
	store := unversionedStore(t, path)
	job := Job{Service: Radarr, CollectionError: "incomplete_download"}
	if err := store.db.Create(&job).Error; err != nil {
		t.Fatal(err)
	}
	// Fail after the collection outcome has been written.
	if err := store.db.Exec("UPDATE jobs SET plan = 'invalid json'").Error; err != nil {
		t.Fatal(err)
	}
	if _, err := Open(path, testInputs); err == nil {
		t.Fatal("accepted an invalid saved plan")
	}
	var outcome string
	if err := store.db.Raw("SELECT collection_outcome FROM jobs").Scan(&outcome).Error; err != nil {
		t.Fatal(err)
	}
	if outcome != "" {
		t.Fatalf("failed upgrade left outcome %q", outcome)
	}
	if err := store.db.Exec("UPDATE jobs SET plan = NULL").Error; err != nil {
		t.Fatal(err)
	}
	reopened := openStore(t, path)
	got, err := reopened.Get(t.Context(), job.ID)
	if err != nil || got.CollectionOutcome != OutcomeIncompleteDownload {
		t.Fatalf("retry did not upgrade the job: %+v, %v", got, err)
	}
}
