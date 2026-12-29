use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};

use anyhow::{anyhow, bail, Context, Result};
use serde::Deserialize;

use super::classification::classify;
use super::output::filter_dix_output;
use super::{filter_binary_diff_output, PackageDiff, Revision, TargetKind};

const NIX: &str = env!("DIFF_NIX");
const NIX_BUILD: &str = env!("FLEET_NIX_BUILD");
const DIX: &str = env!("DIFF_DIX");
const GNU_DIFF: &str = env!("DIFF_GNU_DIFF");

const DETECT_TARGET_EXPRESSION: &str = include_str!("detect-target.nix");
const INPUTS: &str = include_str!("inputs.nix");

#[derive(Default, Deserialize)]
pub(super) struct Inputs {
    pub nginx: Option<PathBuf>,
    pub users: BTreeMap<String, Home>,
    pub homebrew: Option<HomebrewManifest>,
}

#[derive(Deserialize)]
pub(super) struct Home {
    pub activation: PathBuf,
    pub session: PathBuf,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub(super) struct HomebrewManifest {
    pub(super) enabled: bool,
    pub(super) brews: Vec<String>,
    pub(super) casks: Vec<String>,
    pub(super) taps: BTreeMap<String, PathBuf>,
}

pub(super) enum RecursiveDiff {
    Identical,
    Different(String),
    Incomplete(String, String),
}

pub(super) trait DiffBackend {
    fn root_patched_inputs(&self, revision: &Revision, link: &Path) -> Result<()>;

    fn detect_target(&self, revision: &Revision) -> Result<Option<TargetKind>>;

    fn build_toplevel(&self, kind: TargetKind, revision: &Revision, out_link: &Path) -> Result<()>;

    fn package_diff(&self, old_link: &Path, new_link: &Path) -> Result<PackageDiff>;

    fn inputs(&self, kind: TargetKind, revision: &Revision, link: &Path) -> Result<Inputs>;

    fn recursive_diff(&self, root: &Path, color: Option<&str>) -> Result<RecursiveDiff>;
}

#[derive(Default)]
pub(super) struct NativeBackend;

impl DiffBackend for NativeBackend {
    fn root_patched_inputs(&self, revision: &Revision, link: &Path) -> Result<()> {
        let mut command = Command::new(NIX_BUILD);
        command
            .args(["--extra-experimental-features", "nix-command flakes"])
            .args([
                "--expr",
                r#"{ ref }: import ((builtins.getFlake ref).outPath + "/.tack")"#,
            ])
            .args(["--argstr", "ref", &revision.flake_ref])
            .args(["-A", "_patched", "--out-link"])
            .arg(link);
        checked_output(command, "Unable to prepare patched inputs")?;
        Ok(())
    }

    fn detect_target(&self, revision: &Revision) -> Result<Option<TargetKind>> {
        let mut command = nix_command("eval");
        command
            .args(["--impure", "--raw", "--expr", DETECT_TARGET_EXPRESSION])
            .env("DIFF_FLAKE_REF", &revision.flake_ref)
            .env("DIFF_MACHINE", &revision.machine);
        let value = checked_output(command, "Unable to detect configuration kind")?;
        match value.trim() {
            "nixos" => Ok(Some(TargetKind::Nixos)),
            "darwin" => Ok(Some(TargetKind::Darwin)),
            "missing" => Ok(None),
            other => bail!("Nix returned an unsupported target kind: {other}"),
        }
    }

    fn build_toplevel(&self, kind: TargetKind, revision: &Revision, out_link: &Path) -> Result<()> {
        let machine = &revision.machine;
        let attr = match kind {
            TargetKind::Nixos => {
                format!("nixosConfigurations.{machine}.config.system.build.toplevel")
            }
            TargetKind::Darwin => format!("darwinConfigurations.{machine}.system"),
        };
        let status = nix_command("build")
            .args(["--print-build-logs", "--show-trace", "--out-link"])
            .arg(out_link)
            .arg(format!("{}#{attr}", revision.flake_ref))
            .status()
            .context("Unable to start nix build")?;
        if !status.success() {
            bail!(
                "Unable to build the {} {kind} configuration ({status})",
                revision.side.label()
            );
        }
        Ok(())
    }

    fn package_diff(&self, old_link: &Path, new_link: &Path) -> Result<PackageDiff> {
        let dix = |format: &str| {
            let mut command = Command::new(DIX);
            command
                .args(["--color=never", "diff", "--full", format])
                .arg(old_link)
                .arg(new_link);
            checked_output(command, "dix failed to compare the configurations")
        };

        // Keep merge policy independent of the human report's layout.
        let classification = classify(&dix("--output=json")?).context("Invalid dix comparison")?;
        let output = filter_dix_output(&dix("--output=human")?);
        Ok(PackageDiff {
            classification,
            output,
        })
    }

    fn inputs(&self, kind: TargetKind, revision: &Revision, link: &Path) -> Result<Inputs> {
        let mut command = nix_command("build");
        command
            .args(["--impure", "--expr", INPUTS, "--out-link"])
            .arg(link)
            .envs(revision.environment(kind));
        checked_output(
            command,
            &format!(
                "Unable to build {} comparison inputs",
                revision.side.label()
            ),
        )?;
        serde_json::from_reader(std::fs::File::open(link)?).context("Invalid comparison inputs")
    }

    fn recursive_diff(&self, root: &Path, color: Option<&str>) -> Result<RecursiveDiff> {
        let mut command = Command::new(GNU_DIFF);
        if let Some(color) = color.filter(|_| diff_supports_color()) {
            command.arg(format!("--color={color}"));
        }
        let output = command
            .args(["-ruN", "old", "new"])
            .current_dir(root)
            .env("LC_ALL", "C")
            .output()
            .with_context(|| format!("Unable to start {GNU_DIFF}"))?;

        match output.status.code() {
            Some(0) => Ok(RecursiveDiff::Identical),
            Some(1) => Ok(RecursiveDiff::Different(filter_binary_diff_output(
                &String::from_utf8_lossy(&output.stdout),
            ))),
            Some(2) => Ok(RecursiveDiff::Incomplete(
                filter_binary_diff_output(&String::from_utf8_lossy(&output.stdout)),
                String::from_utf8_lossy(&output.stderr).into_owned(),
            )),
            _ => Err(command_error(
                "diff failed to compare generated configuration",
                &output,
            )),
        }
    }
}

fn nix_command(subcommand: &str) -> Command {
    let mut command = Command::new(NIX);
    command.args([
        "--extra-experimental-features",
        "nix-command flakes",
        subcommand,
    ]);
    command
}

fn checked_output(mut command: Command, description: &str) -> Result<String> {
    let output = command
        .output()
        .with_context(|| format!("Unable to start {:?}", command.get_program()))?;
    if !output.status.success() {
        return Err(command_error(description, &output));
    }
    String::from_utf8(output.stdout)
        .with_context(|| format!("{description} returned non-UTF-8 output"))
}

fn command_error(description: &str, output: &Output) -> anyhow::Error {
    let stderr = String::from_utf8_lossy(&output.stderr);
    let stderr = stderr.trim();
    if stderr.is_empty() {
        anyhow!("{description} (exit status {})", output.status)
    } else {
        anyhow!("{description} (exit status {}): {stderr}", output.status)
    }
}

fn diff_supports_color() -> bool {
    Command::new(GNU_DIFF)
        .args(["--color=never", "-q", "/dev/null", "/dev/null"])
        .status()
        .is_ok_and(|status| status.success())
}
