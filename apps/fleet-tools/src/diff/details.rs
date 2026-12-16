use std::fs;
use std::io::Write;
use std::path::{Component, Path, PathBuf};

use anyhow::{bail, Result};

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
    let preferred_tap = match (qualified_tap, kind) {
        (Some(tap), _) => Some(tap),
        (None, "cask") => Some("homebrew/cask"),
        (None, "brew") => Some("homebrew/core"),
        _ => None,
    };

    let recipe_path = find_recipe(manifest, kind, recipe, preferred_tap)
        .or_else(|| preferred_tap.and_then(|_| find_recipe(manifest, kind, recipe, None)));
    let Some(recipe_path) = recipe_path else {
        writeln!(
            stderr,
            "Unable to find Homebrew {kind} recipe '{token}' in Nix-managed taps."
        )?;
        return Ok(false);
    };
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

pub(super) fn find_recipe(
    manifest: &HomebrewManifest,
    kind: &str,
    recipe: &str,
    required_tap: Option<&str>,
) -> Option<PathBuf> {
    let directory = match kind {
        "brew" => "Formula",
        "cask" => "Casks",
        _ => return None,
    };
    for (tap, root) in &manifest.taps {
        if required_tap.is_some_and(|required| canonical_tap(tap) != required) {
            continue;
        }
        let root = root.join(directory);
        for candidate in [
            root.join(recipe.chars().next()?.to_string())
                .join(format!("{recipe}.rb")),
            root.join(format!("{recipe}.rb")),
        ] {
            if candidate.is_file() {
                return Some(candidate);
            }
        }
        if let Some(candidate) = find_file_recursive(&root, &format!("{recipe}.rb")) {
            return Some(candidate);
        }
    }
    None
}

pub(super) fn canonical_tap(tap: &str) -> String {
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

fn find_file_recursive(root: &Path, filename: &str) -> Option<PathBuf> {
    let mut entries: Vec<_> = fs::read_dir(root).ok()?.filter_map(Result::ok).collect();
    entries.sort_by_key(|entry| entry.file_name());
    for entry in entries {
        let path = entry.path();
        if path.is_file() && entry.file_name() == filename {
            return Some(path);
        }
        if path.is_dir() {
            if let Some(found) = find_file_recursive(&path, filename) {
                return Some(found);
            }
        }
    }
    None
}
