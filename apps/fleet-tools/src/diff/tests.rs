use std::cell::RefCell;
use std::collections::BTreeMap;
use std::fs;
use std::os::unix::fs::{symlink, PermissionsExt};
use std::path::{Path, PathBuf};

use tempfile::TempDir;

use super::{
    copy_generated_path, filter_binary_diff_output, materialize_homebrew_revision,
    normalize_store_paths, run_with_backend, Classification, DiffBackend, DiffOptions,
    GeneratedPath, GitCheckout, HomebrewManifest, PackageDiff, RecursiveDiff, Revision,
    RevisionSide, TargetKind, TargetRequest,
};

struct FakeBackend {
    old_kind: Option<TargetKind>,
    new_kind: Option<TargetKind>,
    builds: RefCell<Vec<(RevisionSide, TargetKind)>>,
    roots: RefCell<BTreeMap<RevisionSide, PathBuf>>,
    details: bool,
    fixture: TempDir,
}

impl FakeBackend {
    fn new(kind: TargetKind, details: bool) -> Self {
        let fixture = TempDir::new().expect("backend fixture");
        if details {
            for side in [RevisionSide::Old, RevisionSide::New] {
                let label = side.label();
                fs::write(
                    fixture.path().join(format!("nginx-{label}.conf")),
                    format!("nginx={label}\n"),
                )
                .expect("nginx fixture");
                let activation = fixture.path().join(format!("activation-{label}"));
                fs::create_dir_all(activation.join("home-files/.config"))
                    .expect("Home Manager fixture");
                fs::write(activation.join("activate"), format!("activate={label}\n"))
                    .expect("activation script");
                fs::write(
                    activation.join("home-files/.config/hm.conf"),
                    format!("home={label}\n"),
                )
                .expect("Home Manager config");
                let session = fixture.path().join(format!("session-{label}"));
                fs::create_dir_all(session.join("etc/profile.d")).expect("session fixture");
                fs::write(
                    session.join("etc/profile.d/hm-session-vars.sh"),
                    format!("session={label}\n"),
                )
                .expect("session variables");
            }
        }
        Self {
            old_kind: Some(kind),
            new_kind: Some(kind),
            builds: RefCell::new(Vec::new()),
            roots: RefCell::new(BTreeMap::new()),
            details,
            fixture,
        }
    }

    fn require_inputs(&self, revision: &Revision) -> anyhow::Result<()> {
        let roots = self.roots.borrow();
        let link = roots.get(&revision.side).expect("missing patched inputs");
        assert_eq!(fs::read_to_string(link)?, revision.id);
        Ok(())
    }
}

impl DiffBackend for FakeBackend {
    fn root_patched_inputs(&self, revision: &Revision, link: &Path) -> anyhow::Result<()> {
        fs::write(link, &revision.id)?;
        self.roots
            .borrow_mut()
            .insert(revision.side, link.to_owned());
        Ok(())
    }

    fn detect_target(&self, revision: &Revision) -> anyhow::Result<Option<TargetKind>> {
        self.require_inputs(revision)?;
        Ok(match revision.side {
            RevisionSide::Old => self.old_kind,
            RevisionSide::New => self.new_kind,
        })
    }

    fn build_toplevel(
        &self,
        kind: TargetKind,
        revision: &Revision,
        out_link: &Path,
    ) -> anyhow::Result<()> {
        self.builds.borrow_mut().push((revision.side, kind));
        if self.details {
            fs::create_dir_all(out_link.join("etc/nix"))?;
            fs::create_dir_all(out_link.join("bin"))?;
            let hash = match revision.side {
                RevisionSide::Old => "11111111111111111111111111111111",
                RevisionSide::New => "22222222222222222222222222222222",
            };
            fs::write(
                out_link.join("etc/nix/nix.conf"),
                format!("store=/nix/store/{hash}-same-package/bin\n"),
            )?;
            fs::write(out_link.join("etc/issue"), "release metadata\n")?;
            fs::write(out_link.join("activate"), format!("activate={hash}\n"))?;
            fs::write(
                out_link.join("bin/switch-to-configuration"),
                format!("switch={hash}\n"),
            )?;
        }
        Ok(())
    }

    fn package_diff(&self, _old_link: &Path, _new_link: &Path) -> anyhow::Result<PackageDiff> {
        Ok(PackageDiff {
            classification: Classification::Unchanged,
            output: "PATHS: 0 -> 0 (+0, -0)\nSIZE: 0 bytes -> 0 bytes (0 bytes)\n".into(),
        })
    }

    fn inputs(
        &self,
        _kind: TargetKind,
        revision: &Revision,
        _link: &Path,
    ) -> anyhow::Result<super::backend::Inputs> {
        self.require_inputs(revision)?;
        let label = revision.side.label();
        let root = self.fixture.path();
        let home = super::backend::Home {
            activation: root.join(format!("activation-{label}")),
            session: root.join(format!("session-{label}")),
        };
        Ok(super::backend::Inputs {
            nginx: Some(root.join(format!("nginx-{label}.conf"))),
            users: BTreeMap::from([("ihrachyshka".to_owned(), home)]),
            homebrew: None,
        })
    }

    fn recursive_diff(&self, root: &Path, _color: Option<&str>) -> anyhow::Result<RecursiveDiff> {
        assert_eq!(
            fs::read_to_string(root.join("old/system/etc/nix/nix.conf"))?,
            "store=/nix/store/<path>/bin\n"
        );
        assert!(!root.join("old/system/etc/issue").exists());
        assert_eq!(
            fs::read_to_string(root.join("new/system/services/nginx.conf"))?,
            "nginx=new\n"
        );
        assert_eq!(
            fs::read_to_string(
                root.join("old/home-manager/ihrachyshka/home-files/.config/hm.conf")
            )?,
            "home=old\n"
        );
        assert_eq!(
            fs::read_to_string(root.join(
                "new/home-manager/ihrachyshka/session-vars/etc/profile.d/hm-session-vars.sh"
            ))?,
            "session=new\n"
        );
        Ok(RecursiveDiff::Different(
            "@@ -1 +1 @@\n-before\n+No generated config differences.\n".to_owned(),
        ))
    }
}

fn test_checkout() -> (TempDir, GitCheckout, String, String) {
    let directory = TempDir::new().expect("temporary repository");
    fs::write(directory.path().join("flake.nix"), "{}\n").expect("flake marker");
    let repository = gix::init(directory.path()).expect("initialize repository");
    let signature =
        gix::actor::SignatureRef::from_bytes(b"Test User <test@example.invalid> 1700000000 +0000")
            .expect("valid signature");
    let tree = repository.empty_tree().id;
    let old = repository
        .commit_as(
            signature,
            signature,
            "HEAD",
            "old",
            tree,
            std::iter::empty::<gix::ObjectId>(),
        )
        .expect("create old commit")
        .detach();
    let new = repository
        .commit_as(signature, signature, "HEAD", "new", tree, [old])
        .expect("create new commit")
        .detach();
    drop(repository);
    let checkout = GitCheckout::discover(Some(directory.path())).expect("discover checkout");
    (directory, checkout, old.to_string(), new.to_string())
}

#[test]
fn target_parser_accepts_short_and_flake_attribute_names() {
    assert_eq!(
        "frame".parse::<TargetRequest>().expect("short target"),
        TargetRequest {
            machine: "frame".to_owned(),
            explicit_kind: None,
        }
    );
    assert_eq!(
        ".#nixosConfigurations.frame.config.system.build.toplevel"
            .parse::<TargetRequest>()
            .expect("NixOS attribute"),
        TargetRequest {
            machine: "frame".to_owned(),
            explicit_kind: Some(TargetKind::Nixos),
        }
    );
    assert_eq!(
        "#darwinConfigurations.mair.system"
            .parse::<TargetRequest>()
            .expect("Darwin attribute"),
        TargetRequest {
            machine: "mair".to_owned(),
            explicit_kind: Some(TargetKind::Darwin),
        }
    );
}

#[test]
fn workflow_reports_closure_totals_and_keeps_diagnostics_separate() {
    let (_directory, checkout, old, new) = test_checkout();
    let backend = FakeBackend::new(TargetKind::Nixos, false);
    let options = DiffOptions {
        details: false,
        generated_paths: Vec::new(),
        target: "frame".parse().expect("known target"),
        old_revision: old,
        new_revision: new,
        new_output: None,
    };
    let mut stdout = Vec::new();
    let mut stderr = Vec::new();

    run_with_backend(&options, &checkout, &backend, &mut stdout, &mut stderr)
        .expect("run configuration diff");

    assert_eq!(
        String::from_utf8(stdout).expect("UTF-8 output"),
        "PATHS: 0 -> 0 (+0, -0)\nSIZE: 0 bytes -> 0 bytes (0 bytes)\n"
    );
    let stderr = String::from_utf8(stderr).expect("UTF-8 diagnostics");
    assert!(stderr.contains("Building nixos configuration frame at old"));
    assert!(stderr.contains("Building nixos configuration frame at new"));
    assert!(stderr.contains("Diffing nixos configuration frame:"));
}

#[test]
fn workflow_reports_new_only_machine_without_building() {
    let (_directory, checkout, old, new) = test_checkout();
    let mut backend = FakeBackend::new(TargetKind::Nixos, false);
    backend.old_kind = None;
    let options = DiffOptions {
        details: false,
        generated_paths: Vec::new(),
        target: "frame".parse().expect("known target"),
        old_revision: old,
        new_revision: new,
        new_output: None,
    };
    let mut stdout = Vec::new();
    let mut stderr = Vec::new();

    run_with_backend(&options, &checkout, &backend, &mut stdout, &mut stderr)
        .expect("report new-only target");

    assert!(backend.builds.into_inner().is_empty());
    assert_eq!(
        String::from_utf8(stdout).expect("UTF-8 output"),
        "Machine 'frame' is present only in the new revision; no old configuration exists to diff.\n"
    );
    assert!(stderr.is_empty());
}

#[test]
fn workflow_reuses_the_supplied_darwin_output() {
    let (_directory, checkout, old, new) = test_checkout();
    let backend = FakeBackend::new(TargetKind::Darwin, false);
    let options = DiffOptions {
        details: false,
        generated_paths: Vec::new(),
        target: "mair".parse().expect("known target"),
        old_revision: old,
        new_revision: new,
        new_output: Some(backend.fixture.path().to_owned()),
    };

    run_with_backend(
        &options,
        &checkout,
        &backend,
        &mut Vec::new(),
        &mut Vec::new(),
    )
    .expect("run Darwin diff");

    assert_eq!(
        backend.builds.into_inner(),
        [(RevisionSide::Old, TargetKind::Darwin)]
    );
}

#[test]
fn detailed_workflow_materializes_system_nginx_and_home_manager_data() {
    let (_directory, checkout, old, new) = test_checkout();
    let backend = FakeBackend::new(TargetKind::Nixos, true);
    let options = DiffOptions {
        details: true,
        generated_paths: Vec::new(),
        target: "frame".parse().expect("known target"),
        old_revision: old,
        new_revision: new,
        new_output: None,
    };
    let mut stdout = Vec::new();

    let result = run_with_backend(&options, &checkout, &backend, &mut stdout, &mut Vec::new())
        .expect("run detailed diff");

    assert_eq!(result, Classification::Major);
    assert!(backend.roots.borrow().values().all(|link| !link.exists()));
    assert!(String::from_utf8(stdout)
        .unwrap()
        .contains("+No generated config differences."));
}

#[test]
fn generated_paths_reject_absolute_and_parent_components() {
    for path in ["", "/etc", "..", "../etc", "etc/../secret"] {
        assert!(path.parse::<GeneratedPath>().is_err(), "accepted {path:?}");
    }
    assert_eq!(
        "etc/nix/nix.conf"
            .parse::<GeneratedPath>()
            .expect("relative path")
            .as_path(),
        Path::new("etc/nix/nix.conf")
    );
}

#[test]
fn native_git_checkout_resolves_commits_without_git_cli() {
    let directory = TempDir::new().expect("temporary repository");
    fs::write(directory.path().join("flake.nix"), "{}\n").expect("flake marker");
    let repository = gix::init(directory.path()).expect("initialize repository");
    let signature =
        gix::actor::SignatureRef::from_bytes(b"Test User <test@example.invalid> 1700000000 +0000")
            .expect("valid signature");
    let commit = repository
        .commit_as(
            signature,
            signature,
            "HEAD",
            "initial",
            repository.empty_tree().id,
            std::iter::empty::<gix::ObjectId>(),
        )
        .expect("create commit")
        .detach();
    drop(repository);

    let checkout = GitCheckout::discover(Some(directory.path())).expect("discover checkout");
    let revision = checkout
        .revision(RevisionSide::New, "HEAD", "frame")
        .expect("resolve HEAD");
    assert_eq!(revision.id, commit.to_string());
    assert_eq!(
        revision.flake_ref,
        format!(
            "git+file://{}?rev={commit}",
            directory
                .path()
                .canonicalize()
                .expect("canonical path")
                .display()
        )
    );
    assert!(checkout
        .revision(RevisionSide::Old, "missing", "frame")
        .is_err());
}

#[test]
fn store_paths_are_normalized_in_plain_and_roff_text() {
    let hash = "11111111111111111111111111111111";
    assert_eq!(
        normalize_store_paths(&format!(
            "plain=/nix/store/{hash}-same-package/bin roff=/nix/store/{hash}\\-source/modules\n"
        )),
        "plain=/nix/store/<path>/bin roff=/nix/store/<path>/modules\n"
    );
}

#[test]
fn store_path_normalization_preserves_mount_options_and_separators() {
    let hash = "0123456789abcdfghijklmnpqrsvwxyz";
    for mode in ["ro", "rw"] {
        let input = format!("/nix/store/{hash}-pkg+1_2.3?x=y:{mode},/nix/store/{hash}\\-pkg\\-2;");
        assert_eq!(
            normalize_store_paths(&input),
            format!("/nix/store/<path>:{mode},/nix/store/<path>;")
        );
    }
}

#[test]
fn a_broken_parent_is_not_a_missing_optional_path() {
    let tree = TempDir::new().unwrap();
    let path = tree.path().join("etc/config");
    assert!(!super::path_exists(&path).unwrap());
    symlink("etc", tree.path().join("etc")).unwrap();
    assert!(super::path_exists(&path).is_err());
}

#[test]
fn generated_tree_copy_normalizes_text_and_skips_package_noise() {
    let source = TempDir::new().expect("source tree");
    let destination = TempDir::new().expect("destination tree");
    let etc = source.path().join("etc");
    fs::create_dir_all(etc.join("nix")).expect("nix directory");
    fs::create_dir_all(etc.join("ssl")).expect("SSL directory");
    fs::create_dir(source.path().join("certificates")).expect("certificate directory");
    symlink("../../certificates", etc.join("ssl/certs")).expect("certificate link");
    fs::create_dir_all(etc.join("test-links")).expect("link directory");
    let config = etc.join("nix/nix.conf");
    fs::write(
        &config,
        "store=/nix/store/11111111111111111111111111111111-same-package/bin\n",
    )
    .expect("config");
    fs::set_permissions(&config, fs::Permissions::from_mode(0o444)).expect("readonly config");
    fs::write(etc.join("issue"), "release metadata\n").expect("issue");
    fs::write(
        etc.join("ssl/certs/ca-bundle.crt"),
        "generated certificates\n",
    )
    .expect("certificate bundle");
    fs::write(etc.join("test-links/cache.bin"), b"\0binary\n").expect("binary file");
    symlink("missing-target", etc.join("test-links/broken")).expect("broken symlink");

    copy_generated_path(source.path(), destination.path(), Path::new("etc"))
        .expect("copy generated tree");

    assert_eq!(
        fs::read_to_string(destination.path().join("etc/nix/nix.conf")).expect("normalized config"),
        "store=/nix/store/<path>/bin\n"
    );
    assert!(
        fs::metadata(destination.path().join("etc/nix/nix.conf"))
            .expect("config metadata")
            .permissions()
            .mode()
            & 0o200
            != 0
    );
    assert!(!destination.path().join("etc/issue").exists());
    assert!(!destination
        .path()
        .join("etc/ssl/certs/ca-bundle.crt")
        .exists());
    assert_eq!(
        fs::read(destination.path().join("etc/test-links/cache.bin")).expect("binary copy"),
        b"\0binary\n"
    );
    assert_eq!(
        fs::read_to_string(destination.path().join("etc/test-links/broken"))
            .expect("broken link marker"),
        "broken symlink -> missing-target\n"
    );
}

#[test]
fn generated_tree_copy_keeps_external_links_without_reading_targets() {
    let source = TempDir::new().expect("source tree");
    let outside = TempDir::new().expect("outside tree");
    let destination = TempDir::new().expect("destination tree");
    fs::create_dir(source.path().join("etc")).expect("etc directory");
    fs::write(outside.path().join("secret"), "private content\n").expect("secret");
    fs::write(source.path().join("etc/config"), "safe content\n").expect("config");
    symlink("config", source.path().join("etc/local")).expect("local link");
    symlink(
        outside.path().join("secret"),
        source.path().join("etc/external"),
    )
    .expect("external link");
    symlink(
        outside.path().join("missing"),
        source.path().join("etc/dangling"),
    )
    .expect("dangling external link");
    symlink("external", source.path().join("etc/indirect")).expect("indirect link");
    symlink(".", source.path().join("etc/cycle")).expect("cycle");
    symlink("/", source.path().join("etc/root")).expect("root link");

    copy_generated_path(source.path(), destination.path(), Path::new("etc"))
        .expect("copy generated tree");

    assert_eq!(
        fs::read_to_string(destination.path().join("etc/local")).unwrap(),
        "safe content\n"
    );
    for (name, target) in [
        ("external", "secret"),
        ("dangling", "missing"),
        ("indirect", "secret"),
    ] {
        assert_eq!(
            fs::read_to_string(destination.path().join("etc").join(name)).unwrap(),
            format!("symlink -> {}\n", outside.path().join(target).display())
        );
    }
    assert!(fs::read_to_string(destination.path().join("etc/cycle"))
        .unwrap()
        .starts_with("symlink cycle -> "));
    assert_eq!(
        fs::read_to_string(destination.path().join("etc/root")).unwrap(),
        "symlink -> /\n"
    );
}

#[test]
fn generated_tree_copy_does_not_trust_an_external_root_link() {
    let workspace = TempDir::new().expect("workspace");
    let outside = TempDir::new().expect("outside tree");
    let destination = TempDir::new().expect("destination tree");
    fs::write(outside.path().join("secret"), "private content\n").expect("secret");
    symlink(outside.path(), workspace.path().join("output")).expect("output link");

    copy_generated_path(
        &workspace.path().join("output"),
        destination.path(),
        Path::new("secret"),
    )
    .expect("copy generated tree");

    assert_eq!(
        fs::read_to_string(destination.path().join("secret")).unwrap(),
        format!("symlink -> {}\n", outside.path().display())
    );
}

#[test]
fn homebrew_materialization_uses_typed_manifest_and_tap_layout() {
    let tap = TempDir::new().expect("tap");
    let destination = TempDir::new().expect("destination");
    fs::create_dir_all(tap.path().join("Casks/s")).expect("cask directory");
    fs::write(
        tap.path().join("Casks/s/sf-symbols.rb"),
        "cask \"sf-symbols\" do\n  version \"8.0\"\nend\n",
    )
    .expect("cask recipe");
    let manifest = HomebrewManifest {
        enabled: true,
        casks: vec!["sf-symbols".to_owned()],
        taps: BTreeMap::from([("homebrew/homebrew-cask".to_owned(), tap.path().to_owned())]),
        ..HomebrewManifest::default()
    };
    let mut stderr = Vec::new();

    assert!(
        materialize_homebrew_revision(&manifest, destination.path(), &mut stderr)
            .expect("materialize cask")
    );
    assert!(stderr.is_empty());
    assert_eq!(
        fs::read_to_string(destination.path().join("homebrew/casks/sf-symbols.rb"))
            .expect("materialized recipe"),
        "cask \"sf-symbols\" do\n  version \"8.0\"\nend\n"
    );
}

#[test]
fn binary_diff_lines_are_removed_without_hiding_text_changes() {
    assert_eq!(
        filter_binary_diff_output(
            "diff -ruN old/a new/a\nBinary files old/cache and new/cache differ\n-old\n+new\n"
        ),
        "diff -ruN old/a new/a\n-old\n+new\n"
    );
}

#[test]
fn homebrew_tokens_reject_traversal_instead_of_writing_outside_tree() {
    let destination = TempDir::new().expect("destination");
    let manifest = HomebrewManifest {
        enabled: true,
        brews: vec!["../escape".to_owned()],
        ..HomebrewManifest::default()
    };
    let mut stderr = Vec::new();

    assert!(
        !materialize_homebrew_revision(&manifest, destination.path(), &mut stderr)
            .expect("skip invalid token")
    );
    assert!(String::from_utf8(stderr)
        .expect("UTF-8 diagnostic")
        .contains("Skipping invalid Homebrew brew token '../escape'."));
    assert!(!destination.path().join("escape.rb").exists());
}

#[test]
fn managed_formulae_support_root_and_nested_recipes() {
    let tap = TempDir::new().unwrap();
    let destination = TempDir::new().unwrap();
    fs::create_dir_all(tap.path().join("Formula/z/deep")).unwrap();
    fs::write(tap.path().join("Formula/z/deep/tool.rb"), "nested").unwrap();
    fs::write(tap.path().join("cocoa-way.rb"), "root").unwrap();
    let manifest = HomebrewManifest {
        enabled: true,
        brews: vec!["owner/tap/tool".into(), "cocoa-way".into()],
        taps: BTreeMap::from([("owner/homebrew-tap".into(), tap.path().to_owned())]),
        ..HomebrewManifest::default()
    };
    materialize_homebrew_revision(&manifest, destination.path(), &mut Vec::new()).unwrap();
    let brews = destination.path().join("homebrew/brews");
    assert_eq!(
        fs::read_to_string(brews.join("owner/tap/tool.rb")).unwrap(),
        "nested"
    );
    assert_eq!(
        fs::read_to_string(brews.join("cocoa-way.rb")).unwrap(),
        "root"
    );
}

#[test]
fn missing_managed_recipes_cannot_fall_back_to_an_unrelated_tap() {
    let tap = TempDir::new().unwrap();
    let other = TempDir::new().unwrap();
    let destination = TempDir::new().unwrap();
    fs::write(other.path().join("tool.rb"), "wrong tap").unwrap();
    let mut manifest = HomebrewManifest {
        enabled: true,
        taps: BTreeMap::from([
            ("owner/homebrew-tap".into(), tap.path().to_owned()),
            ("other/tap".into(), other.path().to_owned()),
        ]),
        ..HomebrewManifest::default()
    };
    for token in ["owner/tap/tool", "missing"] {
        manifest.brews = vec![token.into()];
        let result = materialize_homebrew_revision(&manifest, destination.path(), &mut Vec::new());
        assert!(result.unwrap_err().to_string().contains(token));
    }
    manifest.brews = vec!["external/tap/tool".into()];
    let mut warnings = Vec::new();
    assert!(!materialize_homebrew_revision(&manifest, destination.path(), &mut warnings).unwrap());
    assert!(String::from_utf8(warnings).unwrap().contains("not managed"));
}
