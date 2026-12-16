use std::env;
use std::path::{Path, PathBuf};

use anyhow::{anyhow, bail, Context, Result};

use super::TargetKind;

pub(super) struct GitCheckout {
    repository: gix::Repository,
    root: PathBuf,
}

impl GitCheckout {
    pub(super) fn discover(explicit_root: Option<&Path>) -> Result<Self> {
        let start = explicit_root
            .map(Path::to_path_buf)
            .unwrap_or(env::current_dir().context("Unable to read the current directory")?);
        let repository = crate::repository::discover(&start)?;
        let root = explicit_root
            .unwrap_or(repository.workdir().context("Git repository is bare")?)
            .canonicalize()
            .context("Unable to access the flake root")?;

        if !root.join("flake.nix").is_file() {
            bail!("Repo root does not contain flake.nix: {}", root.display());
        }

        Ok(Self { repository, root })
    }

    pub(super) fn revision(
        &self,
        side: RevisionSide,
        revision: &str,
        machine: &str,
    ) -> Result<Revision> {
        let label = side.label();
        let commit = self
            .repository
            .rev_parse_single(revision)
            .ok()
            .and_then(|id| id.object().ok())
            .and_then(|object| object.peel_to_commit().ok())
            .ok_or_else(|| {
                anyhow!(
                    "Unable to resolve {label} revision '{revision}' in {}.",
                    self.root.display()
                )
            })?;
        let id = commit.id().to_string();
        Ok(Revision {
            side,
            flake_ref: format!("git+file://{}?rev={id}", self.root.display()),
            id,
            machine: machine.to_owned(),
        })
    }
}

#[derive(Clone, Copy, Debug, Eq, Ord, PartialEq, PartialOrd)]
pub(super) enum RevisionSide {
    Old,
    New,
}

impl RevisionSide {
    pub(super) fn label(self) -> &'static str {
        match self {
            Self::Old => "old",
            Self::New => "new",
        }
    }
}

#[derive(Clone, Debug)]
pub(super) struct Revision {
    pub(super) side: RevisionSide,
    pub(super) id: String,
    pub(super) flake_ref: String,
    pub(super) machine: String,
}

impl Revision {
    pub(super) fn environment(&self, kind: TargetKind) -> [(&'static str, &str); 3] {
        [
            ("DIFF_FLAKE_REF", &self.flake_ref),
            ("DIFF_MACHINE", &self.machine),
            ("DIFF_TARGET_KIND", kind.as_str()),
        ]
    }
}
