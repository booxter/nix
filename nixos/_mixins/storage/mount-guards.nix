{
  config,
  lib,
  utils,
  ...
}:
let
  fileSystems = lib.filterAttrs (mount: fs: mount != "/" && fs.enable) config.fileSystems;
  containsPath = mount: path: path == mount || lib.hasPrefix "${mount}/" path;
  isBindMount = fs: builtins.elem "bind" fs.options || builtins.elem "rbind" fs.options;
  mountsForPath =
    path:
    lib.unique (
      lib.concatLists (
        lib.mapAttrsToList (
          mount: fs:
          lib.optionals (containsPath mount path) (
            [ mount ]
            # A bind mount can succeed against a directory on the root disk.
            ++ lib.optionals (isBindMount fs) (
              mountsForPath "${lib.removeSuffix "/" fs.device}${lib.removePrefix mount path}"
            )
          )
        ) fileSystems
      )
    );
in
{
  options.systemd.services = lib.mkOption {
    type = lib.types.attrsOf (
      lib.types.submodule {
        options.unitConfig = lib.mkOption {
          apply =
            unit:
            let
              paths = lib.toList (unit.RequiresMountsFor or [ ]);
              mounts = lib.unique (lib.concatMap mountsForPath paths);
              units = map (mount: "${utils.escapeSystemdPath mount}.mount") mounts;
            in
            unit
            // lib.optionalAttrs (mounts != [ ]) {
              # RequiresMountsFor skips masked units. Explicit dependencies also
              # require the real filesystem when an automount covers the path.
              Requires = lib.toList (unit.Requires or [ ]) ++ units;
              After = lib.toList (unit.After or [ ]) ++ units;
              AssertPathIsMountPoint = lib.toList (unit.AssertPathIsMountPoint or [ ]) ++ mounts;
            };
        };
      }
    );
  };
}
