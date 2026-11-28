#!/bin/sh
set -eu

source_dir=$1
expression=$2
shift 2

# Keep the patched trees rooted through helper evaluation and activation GC.
roots=$(mktemp -d)
trap 'rm -rf "$roots"' EXIT
nix-build --expr "$expression" --argstr source "$source_dir" --out-link "$roots/patched"
"$@"
