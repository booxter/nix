use std::fmt;
use std::io::Write;

use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize)]
#[serde(rename_all = "lowercase")]
pub(super) enum Classification {
    Unchanged,
    Minor,
    Major,
    Error,
}

#[derive(Debug, Deserialize)]
pub(super) struct PackageDiff {
    diffs: Vec<Change>,
    paths: Paths,
    size_old: u64,
    size_new: u64,
}

#[derive(Debug, Deserialize)]
struct Paths {
    old: u64,
    new: u64,
    added: u64,
    removed: u64,
}

#[derive(Debug, Deserialize)]
struct Change {
    name: String,
    kind: String,
    status: String,
    size_delta: i64,
    versions: Vec<VersionChange>,
}

#[derive(Debug, Deserialize)]
struct Version {
    name: Option<String>,
}

impl fmt::Display for Version {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.name.as_deref().unwrap_or("unversioned"))
    }
}

#[derive(Debug, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
enum VersionChange {
    Added {
        version: Version,
    },
    Removed {
        version: Version,
    },
    Changed {
        old: Version,
        new: Version,
    },
    AmountChanged {
        version: Version,
        old_amount: u64,
        new_amount: u64,
    },
}

fn size(bytes: i128) -> String {
    let mut amount = bytes as f64;
    for unit in ["bytes", "KiB", "MiB", "GiB", "TiB"] {
        if amount.abs() < 1024.0 {
            return if unit == "bytes" {
                format!("{bytes} bytes")
            } else {
                format!("{amount:.2} {unit}")
            };
        }
        amount /= 1024.0;
    }
    format!("{amount:.2} PiB")
}

fn delta(bytes: i128) -> String {
    let sign = if bytes > 0 { "+" } else { "" };
    format!("{sign}{}", size(bytes))
}

impl PackageDiff {
    fn changes(&self) -> impl Iterator<Item = &Change> {
        self.diffs.iter().filter(|change| {
            let name = change.name.as_str();
            !matches!(name, "source" | "darwin-system") && !name.starts_with("nixos-system-")
        })
    }

    pub(super) fn classification(&self) -> Classification {
        if self.changes().any(|change| change.kind != "size") {
            Classification::Major
        } else if self.paths.added != 0 || self.paths.removed != 0 || self.size_old != self.size_new
        {
            Classification::Minor
        } else {
            Classification::Unchanged
        }
    }

    pub(super) fn render(&self, out: &mut impl Write) -> std::io::Result<()> {
        let paths = &self.paths;
        for change in self.changes() {
            let name = &change.name;
            write!(out, "{} {name}", change.status)?;
            for version in &change.versions {
                match version {
                    VersionChange::Added { version } => write!(out, " +{version}")?,
                    VersionChange::Removed { version } => write!(out, " -{version}")?,
                    VersionChange::Changed { old, new } => write!(out, " {old} -> {new}")?,
                    VersionChange::AmountChanged {
                        version,
                        old_amount,
                        new_amount,
                    } => {
                        write!(out, " {version} ({old_amount} -> {new_amount})")?;
                    }
                }
            }
            writeln!(out, " ({})", delta(change.size_delta.into()))?;
        }

        writeln!(
            out,
            "PATHS: {} -> {} (+{}, -{})",
            paths.old, paths.new, paths.added, paths.removed
        )?;
        writeln!(
            out,
            "SIZE: {} -> {} ({})",
            size(self.size_old.into()),
            size(self.size_new.into()),
            delta(i128::from(self.size_new) - i128::from(self.size_old))
        )?;
        Ok(())
    }
}
