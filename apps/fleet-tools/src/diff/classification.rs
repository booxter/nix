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
    name: String,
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

impl PackageDiff {
    pub(super) fn report(&self, out: &mut impl Write) -> std::io::Result<Classification> {
        let paths = &self.paths;
        let mut result = if paths.added + paths.removed == 0 && self.size_old == self.size_new {
            Classification::Unchanged
        } else {
            Classification::Minor
        };

        for change in &self.diffs {
            let name = &change.name;
            if name == "source" || name == "darwin-system" || name.starts_with("nixos-system-") {
                continue;
            }
            if change.kind != "size" {
                result = Classification::Major;
            }
            write!(out, "{} {name}", change.status)?;
            for version in &change.versions {
                match version {
                    VersionChange::Added { version } => write!(out, " +{}", version.name)?,
                    VersionChange::Removed { version } => write!(out, " -{}", version.name)?,
                    VersionChange::Changed { old, new } => {
                        write!(out, " {} -> {}", old.name, new.name)?
                    }
                    VersionChange::AmountChanged {
                        version,
                        old_amount,
                        new_amount,
                    } => {
                        write!(out, " {} ({old_amount} -> {new_amount})", version.name)?;
                    }
                }
            }
            writeln!(out, " ({:+} bytes)", change.size_delta)?;
        }

        writeln!(
            out,
            "PATHS: {} -> {} (+{}, -{})",
            paths.old, paths.new, paths.added, paths.removed
        )?;
        writeln!(
            out,
            "SIZE: {} -> {} bytes ({:+} bytes)",
            self.size_old,
            self.size_new,
            i128::from(self.size_new) - i128::from(self.size_old)
        )?;
        Ok(result)
    }
}
