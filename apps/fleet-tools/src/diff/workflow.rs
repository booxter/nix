use std::collections::BTreeMap;
use std::env;
use std::io::{self, IsTerminal, Write};
use std::path::{Path, PathBuf};

use anyhow::{bail, Context, Result};

use super::{details::BuiltRevision, RecursiveDiff};
use crate::HostInventory;

use super::{
    run_detail_diff, Classification, DiffBackend, DiffOptions, GeneratedPath, GitCheckout,
    NativeBackend, Revision, RevisionSide, TargetKind, TargetRequest,
};

const TARGET_ALIASES_JSON: &str = env!("DIFF_TARGET_ALIASES_JSON");

pub fn execute(options: &DiffOptions, json: bool) -> Result<()> {
    let run = |mut stdout: &mut dyn Write| {
        let explicit_root = env::var_os("DIFF_CONFIG_REPO_ROOT").map(PathBuf::from);
        let checkout = GitCheckout::discover(explicit_root.as_deref())?;
        run_with_backend(
            options,
            &checkout,
            &NativeBackend,
            &mut stdout,
            &mut io::stderr().lock(),
        )
    };
    if !json {
        return run(&mut io::stdout().lock()).map(|_| ());
    }

    let mut output = Vec::new();
    let result = run(&mut output);
    let classification = result.as_ref().copied().unwrap_or(Classification::Error);
    let report = serde_json::json!({
        "classification": classification,
        "output": String::from_utf8(output)?,
        "error": result.as_ref().err().map(|error| format!("{error:#}")),
    });
    println!("{report}");
    result.map(|_| ())
}

pub(super) fn run_with_backend(
    options: &DiffOptions,
    checkout: &GitCheckout,
    backend: &impl DiffBackend,
    stdout: &mut impl Write,
    stderr: &mut impl Write,
) -> Result<Classification> {
    let mut target = options.target.clone();
    resolve_known_target(&mut target)?;

    let old = checkout.revision(RevisionSide::Old, &options.old_revision, &target.machine)?;
    let new = checkout.revision(RevisionSide::New, &options.new_revision, &target.machine)?;

    // Even target detection evaluates nixpkgs. Keep both trees alive through the detailed diff.
    let roots = tempfile::tempdir().context("creating GC roots for patched inputs")?;
    for revision in [&old, &new] {
        let side = revision.side.label();
        backend
            .root_patched_inputs(revision, &roots.path().join(side))
            .with_context(|| format!("preparing {side} revision {}", revision.id))?;
    }

    let old_kind = matching_kind(backend.detect_target(&old)?, target.explicit_kind);
    let new_kind = matching_kind(backend.detect_target(&new)?, target.explicit_kind);
    let kind = match (old_kind, new_kind) {
        (None, Some(_)) => {
            writeln!(
                stdout,
                "Machine '{}' is present only in the new revision; no old configuration exists to diff.",
                target.machine
            )?;
            return Ok(Classification::Major);
        }
        (Some(_), None) => {
            writeln!(
                stdout,
                "Machine '{}' is present only in the old revision; no new configuration exists to diff.",
                target.machine
            )?;
            return Ok(Classification::Major);
        }
        (None, None) => bail!("Machine '{}' must exist in at least one revision.", target.machine),
        (Some(old_kind), Some(new_kind)) if old_kind != new_kind => bail!(
            "Machine '{}' changed configuration kind between revisions.\nold revision: {old_kind}; new revision: {new_kind}",
            target.machine
        ),
        (Some(kind), Some(_)) => kind,
    };

    let keep = env::var("DIFF_CONFIG_KEEP_TMP").is_ok_and(|value| value == "1");
    let workspace = tempfile::Builder::new()
        .prefix("diff-config.")
        .disable_cleanup(keep)
        .tempdir()?;
    if keep {
        writeln!(
            stderr,
            "Keeping temporary output links in {}",
            workspace.path().display()
        )?;
    }
    let old_link = workspace.path().join("old");
    let new_link = workspace.path().join("new");
    build_revision(backend, kind, &old, &old_link, stderr)?;
    if let Some(output) = &options.new_output {
        std::os::unix::fs::symlink(output.canonicalize()?, &new_link)?;
    } else {
        build_revision(backend, kind, &new, &new_link, stderr)?;
    }

    writeln!(
        stderr,
        "Diffing {kind} configuration {}: {} -> {}",
        target.machine, old.id, new.id
    )?;
    let packages = backend.package_diff(&old_link, &new_link)?;
    let mut classification = packages.classification;
    stdout.write_all(packages.output.as_bytes())?;

    if options.details {
        let defaults;
        let generated_paths = if options.generated_paths.is_empty() {
            defaults = default_generated_paths(kind);
            &defaults
        } else {
            &options.generated_paths
        };
        let color = env::var("DIFF_CONFIG_DIFF_COLOR")
            .ok()
            .or_else(|| io::stdout().is_terminal().then(|| "always".to_owned()));
        let revisions = [
            BuiltRevision {
                revision: &old,
                link: &old_link,
            },
            BuiltRevision {
                revision: &new,
                link: &new_link,
            },
        ];
        match run_detail_diff(
            backend,
            kind,
            revisions,
            generated_paths,
            workspace.path(),
            color.as_deref(),
            stderr,
        )? {
            RecursiveDiff::Identical => writeln!(stdout, "No generated config differences.")?,
            RecursiveDiff::Different(output) => {
                if !output.is_empty() {
                    stdout.write_all(output.as_bytes())?;
                    classification = Classification::Major;
                }
            }
            RecursiveDiff::Incomplete(output, reason) => {
                stdout.write_all(output.as_bytes())?;
                bail!("Incomplete comparison of generated configuration: {reason}");
            }
        }
    }
    Ok(classification)
}

fn matching_kind(found: Option<TargetKind>, requested: Option<TargetKind>) -> Option<TargetKind> {
    found.filter(|kind| requested.is_none_or(|requested| requested == *kind))
}

fn resolve_known_target(target: &mut TargetRequest) -> Result<()> {
    let inventory = crate::compiled_inventory().context("Compiled fleet inventory is invalid")?;
    let aliases: BTreeMap<String, String> =
        serde_json::from_str(TARGET_ALIASES_JSON).context("Compiled target aliases are invalid")?;
    if !known_machine(&inventory, &aliases, &target.machine) {
        bail!("Unknown machine: {}", target.machine);
    }
    if target.explicit_kind != Some(TargetKind::Darwin) {
        if let Some(resolved) = aliases.get(&target.machine) {
            target.machine.clone_from(resolved);
        }
    }
    Ok(())
}

fn known_machine(
    inventory: &HostInventory,
    aliases: &BTreeMap<String, String>,
    machine: &str,
) -> bool {
    inventory.darwin.contains_key(machine)
        || inventory.nixos.contains_key(machine)
        || aliases.contains_key(machine)
}

fn build_revision(
    backend: &impl DiffBackend,
    kind: TargetKind,
    revision: &Revision,
    out_link: &Path,
    stderr: &mut impl Write,
) -> Result<()> {
    writeln!(
        stderr,
        "Building {kind} configuration {} at {} ({})",
        revision.machine,
        revision.side.label(),
        revision.id
    )?;
    backend.build_toplevel(kind, revision, out_link)
}

fn default_generated_paths(kind: TargetKind) -> Vec<GeneratedPath> {
    let paths: &[&str] = match kind {
        TargetKind::Nixos => &["etc"],
        TargetKind::Darwin => &[
            "etc",
            "Library/LaunchAgents",
            "Library/LaunchDaemons",
            "user/Library/LaunchAgents",
        ],
    };
    paths
        .iter()
        .map(|path| path.parse().expect("default paths are valid"))
        .collect()
}
