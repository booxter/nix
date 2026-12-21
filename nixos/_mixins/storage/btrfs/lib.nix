{
  lib,
  utils,
}:
{
  mountUnit = mountPoint: "${utils.escapeSystemdPath mountPoint}.mount";

  snapshotsPath = mountPoint: if mountPoint == "/" then "/.snapshots" else "${mountPoint}/.snapshots";

  snapshotName =
    mountPoint:
    if mountPoint == "/" then
      "root"
    else
      lib.replaceStrings [ "/" ] [ "-" ] (lib.removePrefix "/" mountPoint);
}
