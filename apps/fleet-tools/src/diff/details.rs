use std::fs;
use std::io::Write;
use std::path::{Component, Path, PathBuf};

use anyhow::{bail, Context, Result};

use super::{
    copy_generated_path, copy_store_path, path_exists, DiffBackend, GeneratedPath,
    HomebrewManifest, RecursiveDiff, Revision, TargetKind,
};

pub(super) struct BuiltRevision<'a> {
    pub revision: &'a Revision,
    pub link: &'a Path,
}

pub(super) fn run_detail_diff(
    backend: &impl DiffBackend,
    kind: TargetKind,
    revisions: [BuiltRevision<'_>; 2],
    generated_paths: &[GeneratedPath],
    workspace: &Path,
    color: Option<&str>,
    stderr: &mut impl Write,
) -> Result<RecursiveDiff> {
    let root = workspace.join("details");
    let mut found = false;
    for built in revisions {
        let label = built.revision.side.label();
        let destination = root.join(label);
        fs::create_dir_all(&destination)?;
        let inputs = backend.inputs(
            kind,
            built.revision,
            &workspace.join(format!("{label}-inputs")),
        )?;
        found |= materialize_system(kind, built.link, generated_paths, &destination)?;
        if let Some(path) = inputs.nginx {
            copy_store_path(
                &path,
                &destination.join("system"),
                Path::new("services/nginx.conf"),
            )?;
            found = true;
        }
        if let Some(manifest) = inputs.homebrew {
            found |= materialize_homebrew_revision(&manifest, &destination, stderr)?;
        }
        for (user, home) in inputs.users {
            let tree = destination.join("home-manager").join(user);
            for path in ["activate", "home-files", "LaunchAgents"] {
                copy_generated_path(&home.activation, &tree, Path::new(path))?;
            }
            copy_store_path(&home.session, &tree, Path::new("session-vars"))?;
            found = true;
        }
    }

    if !found {
        bail!("No generated detail paths found.");
    }
    backend.recursive_diff(&root, color)
}

fn materialize_system(
    kind: TargetKind,
    link: &Path,
    generated_paths: &[GeneratedPath],
    destination: &Path,
) -> Result<bool> {
    let artifacts: &[&str] = match kind {
        TargetKind::Nixos => &["activate", "bin/switch-to-configuration"],
        TargetKind::Darwin => &["activate", "activate-user"],
    };
    let mut found = false;
    let system = destination.join("system");
    let paths = generated_paths
        .iter()
        .map(GeneratedPath::as_path)
        .chain(artifacts.iter().map(Path::new));
    for path in paths {
        if path_exists(&link.join(path))? {
            copy_generated_path(link, &system, path)?;
            found = true;
        }
    }
    Ok(found)
}

pub(super) fn materialize_homebrew_revision(
    manifest: &HomebrewManifest,
    destination: &Path,
    stderr: &mut impl Write,
) -> Result<bool> {
    if !manifest.enabled {
        return Ok(false);
    }
    let mut found = false;
    for token in &manifest.brews {
        found |= materialize_homebrew_recipe(manifest, "brew", token, destination, stderr)?;
    }
    for token in &manifest.casks {
        found |= materialize_homebrew_recipe(manifest, "cask", token, destination, stderr)?;
    }
    Ok(found)
}

fn materialize_homebrew_recipe(
    manifest: &HomebrewManifest,
    kind: &str,
    token: &str,
    destination: &Path,
    stderr: &mut impl Write,
) -> Result<bool> {
    if !valid_homebrew_token(token) {
        writeln!(stderr, "Skipping invalid Homebrew {kind} token '{token}'.")?;
        return Ok(false);
    }
    let recipe = token.rsplit('/').next().expect("token is nonempty");
    let qualified_tap = (token.matches('/').count() >= 2)
        .then(|| token.rsplit_once('/').expect("qualified token").0);
    if let Some(tap) = qualified_tap {
        if !manifest.taps.keys().any(|name| canonical_tap(name) == tap) {
            writeln!(stderr, "Skipping {token}: tap {tap} is not managed by Nix.")?;
            return Ok(false);
        }
    }
    let recipe_path = find_recipe(manifest, kind, recipe, qualified_tap)?
        .with_context(|| format!("Missing Homebrew {kind} recipe '{token}' in Nix-managed taps"))?;
    let destination = destination
        .join("homebrew")
        .join(format!("{kind}s"))
        .join(format!("{token}.rb"));
    if let Some(parent) = destination.parent() {
        fs::create_dir_all(parent)?;
    }
    fs::copy(recipe_path, destination)?;
    Ok(true)
}

fn find_recipe(
    manifest: &HomebrewManifest,
    kind: &str,
    recipe: &str,
    required_tap: Option<&str>,
) -> Result<Option<PathBuf>> {
    let (directory, preferred) = match kind {
        "brew" => ("Formula", "homebrew/core"),
        "cask" => ("Casks", "homebrew/cask"),
        _ => bail!("Unknown Homebrew recipe kind: {kind}"),
    };
    let filename = format!("{recipe}.rb");
    let mut taps: Vec<_> = manifest
        .taps
        .iter()
        .filter(|(tap, _)| required_tap.is_none_or(|required| canonical_tap(tap) == required))
        .collect();
    taps.sort_by_key(|(tap, _)| canonical_tap(tap) != preferred);

    for (_, tap) in &taps {
        let root = tap.join(directory);
        let initial = recipe.chars().next().context("Empty Homebrew recipe")?;
        for candidate in [
            root.join(initial.to_string()).join(&filename),
            root.join(&filename),
        ] {
            if candidate.try_exists()? {
                return Ok(Some(candidate));
            }
        }
        // Some third-party taps keep formulae directly at the repository root.
        if kind == "brew" && tap.join(&filename).try_exists()? {
            return Ok(Some(tap.join(&filename)));
        }
    }
    for (_, tap) in taps {
        let root = tap.join(directory);
        if root.try_exists()? {
            if let Some(candidate) = find_file_recursive(&root, &filename)? {
                return Ok(Some(candidate));
            }
        }
    }
    Ok(None)
}

fn canonical_tap(tap: &str) -> String {
    let Some((owner, repository)) = tap.split_once('/') else {
        return tap.to_owned();
    };
    format!(
        "{owner}/{}",
        repository.strip_prefix("homebrew-").unwrap_or(repository)
    )
}

fn valid_homebrew_token(token: &str) -> bool {
    !token.is_empty()
        && !Path::new(token).is_absolute()
        && !Path::new(token).components().any(|component| {
            matches!(
                component,
                Component::ParentDir | Component::RootDir | Component::Prefix(_)
            )
        })
        && token
            .chars()
            .all(|character| character.is_ascii_alphanumeric() || "@+._/-".contains(character))
}

fn find_file_recursive(root: &Path, filename: &str) -> Result<Option<PathBuf>> {
    let mut entries = fs::read_dir(root)?.collect::<std::io::Result<Vec<_>>>()?;
    entries.sort_by_key(|entry| entry.file_name());
    for entry in entries {
        let path = entry.path();
        if entry.file_type()?.is_dir() {
            if let Some(found) = find_file_recursive(&path, filename)? {
                return Ok(Some(found));
            }
        } else if entry.file_name() == filename {
            return Ok(Some(path));
        }
    }
    Ok(None)
}
