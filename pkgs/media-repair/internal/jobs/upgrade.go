package jobs

import (
	_ "embed"

	"github.com/go-gormigrate/gormigrate/v2"
	"gorm.io/gorm"
)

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
	return tx.AutoMigrate(&Job{}, &Attempt{}, &PlanningResult{})
}

func (store *Store) upgradeHistory(tx *gorm.DB) error {
	if err := tx.Exec(historySQL).Error; err != nil {
		return err
	}

	var jobs []Job
	missing := "length(evidence) > 0 AND coalesce(planning_fingerprint, '') = ''"
	if err := tx.Where(missing).Find(&jobs).Error; err != nil {
		return err
	}
	for _, job := range jobs {
		inputs, err := store.planningInputs(job)
		if err != nil {
			// Obsolete evidence cannot identify a current case. A fresh
			// observation will replace it without reusing the decision.
			continue
		}
		job.PlanningFingerprint = inputs.Fingerprint()
		if err := tx.Model(&job).UpdateColumn("planning_fingerprint", job.PlanningFingerprint).Error; err != nil {
			return err
		}
		if job.State != Observed || job.PlanningAttempts > 0 {
			if err := rememberPlanning(tx, job); err != nil {
				return err
			}
		}
	}
	return nil
}
