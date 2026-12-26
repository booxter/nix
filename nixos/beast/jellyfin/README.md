# Declarative settings

Use library names in `enabledFolderNames` and `orderedViewNames` under
`services.jellyfin.apinix.resources.users`. Account passwords apply only at creation.
Run `apinix-jellyfin-preview` as root to check drift.

## Plugin catalogue

Beast serves its source-built external plugins on loopback. The five built-in
providers remain part of the pinned Jellyfin server package. Jellyfin owns
plugin installation and updates. `apinix-jellyfin` reconciles the desired list
and managed settings.

Each upstream version is padded to four components. The final component becomes
`upstream * 100 + localRevision`, reserving revisions 1–99 for our rebuilds.
Increment `localRevision` when changing a patch or dependency of an existing release.

Deploying makes releases available. Jellyfin's plugin update task installs them.
On first install, Apinix reports a failed run until Jellyfin restarts and loads
the plugins. The next run applies their settings and the Language Tags schedule.
Rolling back Nix restores the catalogue but does
not downgrade plugins already installed by Jellyfin.
