use std::fs::File;

use anyhow::Result;
use serde::Serialize;
use tempfile::TempDir;

use super::{Classification, DiffBackend, NativeBackend, PackageDiff};

const MIB: u64 = 1024 * 1024;

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct Package {
    path: String,
    nar_size: u64,
}

impl Package {
    fn new(hash: u8, name: &str, nar_size: u64) -> Self {
        Self {
            path: format!("/nix/store/{hash:032}-{name}"),
            nar_size,
        }
    }
}

#[derive(Clone, Serialize)]
struct Snapshot {
    version: u32,
    path: String,
    closure: Vec<Package>,
    selected: Vec<String>,
}

impl Snapshot {
    fn new(hash: u8, packages: Vec<Package>) -> Self {
        let root = Package::new(hash, "nixos-system-dix-test-1.0", 128);
        let selected = packages
            .iter()
            .map(|package| package.path.clone())
            .collect();
        let path = root.path.clone();
        let mut closure = packages;
        closure.push(root);

        Self {
            version: 1,
            path,
            closure,
            selected,
        }
    }
}

fn compare(old: &Snapshot, new: &Snapshot) -> Result<PackageDiff> {
    let directory = TempDir::new()?;
    let old_path = directory.path().join("old.json");
    let new_path = directory.path().join("new.json");
    serde_json::to_writer(File::create(&old_path)?, old)?;
    serde_json::to_writer(File::create(&new_path)?, new)?;

    // Snapshots exercise the packaged executable without a daemon or host builds.
    NativeBackend.package_diff(&old_path, &new_path)
}

fn assert_classification(old: &Snapshot, new: &Snapshot, expected: Classification) -> String {
    let diff = compare(old, new).expect("packaged dix must compare valid snapshots");
    let mut bytes = Vec::new();
    diff.render(&mut bytes).unwrap();
    let output = String::from_utf8(bytes).unwrap();
    assert!(
        !output.is_empty(),
        "a successful comparison must produce a report"
    );
    assert_eq!(diff.classification(), expected, "report:\n{output}");
    output
}

#[test]
fn packaged_dix_compares_identical_closures() {
    let snapshot = Snapshot::new(1, vec![Package::new(2, "example-1.0", MIB)]);

    assert_classification(&snapshot, &snapshot, Classification::Unchanged);
}

#[test]
fn packaged_dix_reports_size_only_changes_as_minor() {
    let old = Snapshot::new(1, vec![Package::new(2, "example-1.0", MIB)]);
    let new = Snapshot::new(3, vec![Package::new(4, "example-1.0", 3 * MIB)]);

    let report = assert_classification(&old, &new, Classification::Minor);
    assert!(report.contains("1.00 MiB -> 3.00 MiB (+2.00 MiB)"));
}

#[test]
fn packaged_dix_reports_small_size_changes() {
    let old = Snapshot::new(1, vec![Package::new(2, "example-1.0", MIB)]);
    // Below the default 1 MiB display cutoff, but above dix's 8 KiB report floor.
    let new = Snapshot::new(3, vec![Package::new(4, "example-1.0", MIB + 64 * 1024)]);

    let output = assert_classification(&old, &new, Classification::Minor);
    assert!(
        output.contains("example"),
        "small package changes must be reported"
    );
}

#[test]
fn packaged_dix_reports_darwin_metadata_updates_as_minor() {
    let old = Snapshot::new(
        1,
        vec![
            Package::new(2, "darwin-system-26.11.79e0e26", 128),
            Package::new(3, "taps-env", MIB),
        ],
    );
    let new = Snapshot::new(
        4,
        vec![
            Package::new(5, "darwin-system-26.11.3e25052", 128),
            Package::new(6, "taps-env", MIB + 64 * 1024),
        ],
    );

    let output = assert_classification(&old, &new, Classification::Minor);
    assert!(!output.contains("darwin-system"), "report:\n{output}");
    assert!(output.contains("taps-env"), "report:\n{output}");
}

#[test]
fn packaged_dix_reports_package_count_changes_as_major() {
    let package = Package::new(2, "example-1.0", 128);
    let old = Snapshot::new(1, vec![package.clone()]);
    let new = Snapshot::new(3, vec![package, Package::new(4, "example-1.0", 128)]);

    let output = assert_classification(&old, &new, Classification::Major);
    assert!(
        output.contains("example"),
        "the additional package must be reported"
    );
}

#[test]
fn packaged_dix_reports_unversioned_packages_gaining_a_version() {
    let old = Snapshot::new(1, vec![Package::new(2, "example", MIB)]);
    let new = Snapshot::new(3, vec![Package::new(4, "example-1.0", MIB)]);

    let output = assert_classification(&old, &new, Classification::Major);
    assert!(output.contains("example unversioned -> 1.0"), "{output}");
}

#[test]
fn packaged_dix_reports_an_upgrade_as_major() {
    let old = Snapshot::new(1, vec![Package::new(2, "example-1.0", MIB)]);
    let new = Snapshot::new(3, vec![Package::new(4, "example-2.0", MIB)]);

    let output = assert_classification(&old, &new, Classification::Major);
    let upgrade = output
        .lines()
        .find(|line| line.contains("example"))
        .expect("the upgraded package must appear in the report");
    assert!(
        upgrade.contains("1.0") && upgrade.contains("2.0"),
        "{upgrade}"
    );
}

#[test]
fn packaged_dix_reports_an_added_package_as_major() {
    let old = Snapshot::new(1, Vec::new());
    let new = Snapshot::new(3, vec![Package::new(4, "example-1.0", MIB)]);

    let output = assert_classification(&old, &new, Classification::Major);
    assert!(
        output.contains("example"),
        "the added package must be reported"
    );
}

#[test]
fn packaged_dix_reports_a_removed_package_as_major() {
    let old = Snapshot::new(1, vec![Package::new(2, "example-1.0", MIB)]);
    let new = Snapshot::new(3, Vec::new());

    let output = assert_classification(&old, &new, Classification::Major);
    assert!(
        output.contains("example"),
        "the removed package must be reported"
    );
}

#[test]
fn packaged_dix_rejects_an_unsupported_snapshot() {
    let old = Snapshot::new(1, vec![Package::new(2, "example-1.0", MIB)]);
    let mut invalid = old.clone();
    invalid.version = u32::MAX;

    let error = compare(&old, &invalid).expect_err("invalid snapshots must fail");
    let diagnostic = format!("{error:#}");
    assert!(diagnostic.contains("snapshot"), "{diagnostic}");
}

#[test]
fn unreadable_detail_tree_is_an_incomplete_comparison() {
    let directory = TempDir::new().unwrap();
    std::fs::create_dir(directory.path().join("old")).unwrap();
    std::os::unix::fs::symlink("new", directory.path().join("new")).unwrap();
    match NativeBackend
        .recursive_diff(directory.path(), None)
        .unwrap()
    {
        super::RecursiveDiff::Incomplete(_, reason) => assert!(reason.contains("new")),
        _ => panic!("unreadable comparison input was silently accepted"),
    }
}
