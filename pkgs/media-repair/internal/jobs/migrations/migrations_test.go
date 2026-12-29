package migrations

import (
	"errors"
	"testing"

	"github.com/go-gormigrate/gormigrate/v2"
	"gorm.io/driver/sqlite"
	"gorm.io/gorm"
)

func database(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"))
	if err != nil {
		t.Fatal(err)
	}
	conn, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := conn.Close(); err != nil {
			t.Error(err)
		}
	})
	return db
}

func TestRunLeavesNewJobsAlone(t *testing.T) {
	db := database(t)
	if err := Run(db, nil); err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("INSERT INTO jobs (collection_error, collection_outcome) VALUES ('incomplete_download', '')").Error; err != nil {
		t.Fatal(err)
	}
	if err := Run(db, nil); err != nil {
		t.Fatal(err)
	}
	checkOutcome(t, db, "")
}

func TestRunRejectsUnknownMigrations(t *testing.T) {
	db := database(t)
	future := &gormigrate.Migration{
		ID: "future_schema",
		Migrate: func(tx *gorm.DB) error {
			return tx.Exec("CREATE TABLE future_jobs (id INTEGER PRIMARY KEY)").Error
		},
	}
	if err := gormigrate.New(db, gormigrate.DefaultOptions, []*gormigrate.Migration{future}).Migrate(); err != nil {
		t.Fatal(err)
	}
	if err := Run(db, nil); !errors.Is(err, gormigrate.ErrUnknownPastMigration) {
		t.Fatalf("opening a newer database: %v", err)
	}
}

func TestFailedUpgradeRollsBackAndCanRetry(t *testing.T) {
	db := database(t)
	if err := db.Exec(schemaSQL).Error; err != nil {
		t.Fatal(err)
	}
	// Invalid plan JSON fails after the collection outcome has been written.
	if err := db.Exec(`
		INSERT INTO jobs (collection_error, collection_outcome, plan)
		VALUES ('incomplete_download', '', 'invalid json')
	`).Error; err != nil {
		t.Fatal(err)
	}
	if err := Run(db, nil); err == nil {
		t.Fatal("accepted an invalid saved plan")
	}
	checkOutcome(t, db, "")

	if err := db.Exec("UPDATE jobs SET plan = NULL").Error; err != nil {
		t.Fatal(err)
	}
	if err := Run(db, nil); err != nil {
		t.Fatal(err)
	}
	checkOutcome(t, db, "incomplete_download")
}

func checkOutcome(t *testing.T, db *gorm.DB, want string) {
	t.Helper()
	var outcome string
	if err := db.Raw("SELECT collection_outcome FROM jobs").Row().Scan(&outcome); err != nil {
		t.Fatal(err)
	}
	if outcome != want {
		t.Fatalf("collection outcome %q, want %q", outcome, want)
	}
}
