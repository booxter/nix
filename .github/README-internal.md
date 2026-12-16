# CI

The [build workflow](workflows/build-targets.yml) checks formatting, runs tests,
and builds the full fleet. `ci-success` is the required merge gate.

- Configuration diffs are advisory and compare the base with the merge result
  that CI built.
- Fork builds require the repository owner's approval on the current PR head.
  If authorization ran first, rerun failed jobs after approval. Keep GitHub's
  approval requirement for all external contributors enabled as well.
- Runner hosts also serve interactive users. Linux jobs have an isolated
  filesystem; workspaces are disposable, but Nix caches persist between jobs.
- Only outputs selected by CI build and check jobs go to the public Attic cache.
  Other builds publish only internally.
- Scheduled input update PRs changing only `.tack/pins.lock.json` may auto-merge
  when configuration diffs are available and show no package or generated config
  changes. Size-only changes do not prevent auto-merge.
- Package, Go module, Rust dependency, and OCI image update PRs auto-merge after
  required checks pass.
- A failed scheduled workflow opens an issue assigned to the repository owner.
  Further failures update the issue until a successful scheduled run closes it.
