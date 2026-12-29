#!/bin/sh
set -eu

source_dir=$1
shift

# Keep the patched trees rooted through helper evaluation and activation GC.
roots=$(mktemp -d)
trap 'rm -rf "$roots"' EXIT
nix-build "$source_dir/.tack" -A _patched --out-link "$roots/patched"
"$@"
