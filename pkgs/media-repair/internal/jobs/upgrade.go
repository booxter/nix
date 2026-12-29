package jobs

import (
	_ "embed"

	"github.com/go-gormigrate/gormigrate/v2"
	"gorm.io/gorm"
)

//go:embed schema.sql
var schemaSQL string

//go:embed history.sql
var historySQL string

func (store *Store) migrate() error {
	options := &gormigrate.Options{
		UseTransaction:            true,
		ValidateUnknownMigrations: true,
	}
	migrations := []*gormigrate.Migration{
		{ID: "001_job_schema", Migrate: createJobSchema},
		{ID: "002_normalize_history", Migrate: store.upgradeHistory},
	}
	return gormigrate.New(store.db, options, migrations).Migrate()
}

func createJobSchema(tx *gorm.DB) error {
	return tx.Exec(schemaSQL).Error
}

func (store *Store) upgradeHistory(tx *gorm.DB) error {
	if err := tx.Exec(historySQL).Error; err != nil {
		return err
	}

	// Only the evidence projection needs application code. Copy the saved
	// decision as-is, without decoding it into today's planning models.
	var jobs []struct {
		ID       int64
		Service  Service
		Evidence []byte
	}
	missing := "length(evidence) > 0 AND coalesce(planning_fingerprint, '') = ''"
	if err := tx.Table("jobs").Select("id, service, evidence").Where(missing).Scan(&jobs).Error; err != nil {
		return err
	}
	for _, job := range jobs {
		inputs, err := store.project(job.Service, job.Evidence)
		if err != nil || inputs.Fingerprint() == "" {
			// Obsolete evidence cannot identify a current case. A fresh
			// observation will replace it without reusing the decision.
			continue
		}
		if err := tx.Exec("UPDATE jobs SET planning_fingerprint = ? WHERE id = ?", inputs.Fingerprint(), job.ID).Error; err != nil {
			return err
		}
		if err := tx.Exec(`
			INSERT INTO planning_results
			    (job_id, fingerprint, revision, complete, attempts, retry_at, reason, plan, plan_result)
			SELECT id, planning_fingerprint, revision, state <> 'observed', planning_attempts,
			       retry_at, reason, plan, plan_result
			FROM jobs
			WHERE id = ? AND (state <> 'observed' OR planning_attempts > 0)
			ON CONFLICT (job_id, fingerprint, revision) DO NOTHING
		`, job.ID).Error; err != nil {
			return err
		}
	}
	return nil
}
