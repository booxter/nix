use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize)]
#[serde(rename_all = "lowercase")]
pub(super) enum Classification {
    Unchanged,
    Minor,
    Major,
    Error,
}

#[derive(Debug)]
pub(super) struct PackageDiff {
    pub classification: Classification,
    pub output: String,
}

#[derive(Deserialize)]
struct Comparison {
    diffs: Vec<Change>,
    paths: Paths,
    size_old: u64,
    size_new: u64,
}

#[derive(Deserialize)]
struct Paths {
    added: u64,
    removed: u64,
}

#[derive(Deserialize)]
struct Change {
    name: String,
    kind: String,
}

pub(super) fn ignored_package(name: &str) -> bool {
    matches!(name, "source" | "darwin-system") || name.starts_with("nixos-system-")
}

pub(super) fn classify(json: &str) -> serde_json::Result<Classification> {
    let comparison: Comparison = serde_json::from_str(json)?;
    let major = comparison
        .diffs
        .iter()
        .any(|change| !ignored_package(&change.name) && change.kind != "size");
    if major {
        Ok(Classification::Major)
    } else if comparison.paths.added != 0
        || comparison.paths.removed != 0
        || comparison.size_old != comparison.size_new
    {
        Ok(Classification::Minor)
    } else {
        Ok(Classification::Unchanged)
    }
}
