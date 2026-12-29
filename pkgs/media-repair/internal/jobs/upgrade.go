package jobs

import (
	_ "embed"

	"gorm.io/gorm"
)

//go:embed history.sql
var historySQL string

// AutoMigrate adds columns. Normalize their contents once, in the same
// transaction as the version marker, before any worker reads a job.
func (store *Store) upgradeHistory(tx *gorm.DB) error {
	var version int
	if err := tx.Raw("PRAGMA user_version").Scan(&version).Error; err != nil {
		return err
	}
	if version != 0 {
		return nil
	}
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
	return tx.Exec("PRAGMA user_version = 1").Error
}
