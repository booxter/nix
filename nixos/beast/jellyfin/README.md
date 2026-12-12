# Declarative settings

`services.jellyfin.declarative` uses Jellyfin API field names. Omitted fields
stay unmanaged. Lists replace the declared collection. Use library names in
`EnabledFolders` and `OrderedViews`. Account passwords apply only at creation.
Run `jellyfin-config-preview` as root to check drift (exit 2).

When updating Jellyfin, update the OpenAPI hash in
[`schema/default.nix`](../../_mixins/jellyfin/schema/default.nix) and run
`nix run .#update-jellyfin-schema`.

## Plugin catalogue

Beast serves its source-built external plugins on loopback. The five built-in
providers remain part of the pinned Jellyfin server package. Jellyfin owns
plugin installation and updates. `jellyfin-config` reconciles the desired list
and managed settings.

Each upstream version is padded to four components. The final component becomes
`upstream * 100 + localRevision`, reserving revisions 1–99 for our rebuilds.
Increment `localRevision` when changing a patch or dependency of an existing release.

Deploying makes releases available. Jellyfin's plugin update task installs them;
a server restart loads them. Rolling back Nix restores the catalogue but does
not downgrade plugins already installed by Jellyfin.
