package migrations

import (
	_ "embed"

	"gorm.io/gorm"
)

//go:embed 002_normalize_history.sql
var historySQL string

//go:embed 002_save_planning.sql
var savePlanningSQL string

func normalizeHistory(tx *gorm.DB, fingerprint Fingerprint) error {
	if err := tx.Exec(historySQL).Error; err != nil {
		return err
	}

	// Only the evidence projection needs application code. Copy the saved
	// decision as-is, without decoding it into today's planning models.
	var jobs []struct {
		ID       int64
		Service  string
		Evidence []byte
	}
	missing := "length(evidence) > 0 AND coalesce(planning_fingerprint, '') = ''"
	if err := tx.Table("jobs").Select("id, service, evidence").Where(missing).Scan(&jobs).Error; err != nil {
		return err
	}
	for _, job := range jobs {
		key, err := fingerprint(job.Service, job.Evidence)
		if err != nil || key == "" {
			// Obsolete evidence cannot identify a current case. A fresh
			// observation will replace it without reusing the decision.
			continue
		}
		if err := tx.Table("jobs").Where("id = ?", job.ID).UpdateColumn("planning_fingerprint", key).Error; err != nil {
			return err
		}
		if err := tx.Exec(savePlanningSQL, job.ID).Error; err != nil {
			return err
		}
	}
	return nil
}
