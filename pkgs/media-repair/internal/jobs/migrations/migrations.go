package migrations

import (
	_ "embed"

	"github.com/go-gormigrate/gormigrate/v2"
	"gorm.io/gorm"
)

//go:embed 001_job_schema.sql
var schemaSQL string

type Fingerprint func(service string, evidence []byte) (string, error)

// Run applies pending revisions in order before the store accepts work.
func Run(db *gorm.DB, fingerprint Fingerprint) error {
	options := &gormigrate.Options{
		UseTransaction:            true,
		ValidateUnknownMigrations: true,
	}
	revisions := []*gormigrate.Migration{
		{ID: "001_job_schema", Migrate: func(tx *gorm.DB) error {
			return tx.Exec(schemaSQL).Error
		}},
		{ID: "002_normalize_history", Migrate: func(tx *gorm.DB) error {
			return normalizeHistory(tx, fingerprint)
		}},
	}
	return gormigrate.New(db, options, revisions).Migrate()
}
