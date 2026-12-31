{
  lib,
  ...
}:
let
  readPublicKey = import ../../common/_lib/read-public-key.nix { inherit lib; };
in
{
  imports = [ ../_mixins/paperless ];

  system.stateVersion = "25.11";

  host.proxmox.guest = {
    cores = 4;
    memoryGiB = 16;
    diskGiB = 80;
  };

  host.backups.destination = {
    server = "beast";
    publicKey = readPublicKey ./restic.pub;
    # Preserve the existing repository namespace and snapshot history.
    storageName = "orgvm";
  };

  host.paperless = {
    storageProvider = "beast";
    ai = {
      providerHost = "frame";
      textModel = "granite4:32b-a9b-h";
      visionModel = "qwen3-vl:8b-instruct";
    };
  };

  host.vikunja.clients =
    let
      token = {
        expiresAt = "2027-11-01T00:00:00Z";
        permissions = {
          mcp = [ "access" ];
          projects = [
            "read_all"
            "read_one"
            "create"
            "update"
            "views_buckets"
            "views_buckets_create"
            "views_buckets_update"
            "views_buckets_delete"
            "views_buckets_tasks"
            "views_buckets_tasks_update"
          ];
          projects_views = [
            "read_all"
            "read_one"
            "create"
            "update"
          ];
          projects_views_tasks = [ "read_all" ];
          labels = [
            "read_all"
            "read_one"
            "create"
            "update"
          ];
          filters = [
            "read_one"
            "create"
            "update"
            "delete"
          ];
          tasks = [
            "read_all"
            "read_one"
            "create"
            "update"
            "delete"
            "create_bulk"
            "update_bulk"
            "position"
            "attachments_preview"
          ];
          tasks_attachments = [
            "read_all"
            "read_one"
            "create"
            "delete"
          ];
          tasks_comments = [
            "read_all"
            "read_one"
            "create"
            "update"
            "delete"
          ];
          tasks_labels = [
            "read_all"
            "create"
            "delete"
          ];
          tasks_relations = [
            "create"
            "delete"
          ];
        };
      };
    in
    {
      agents = {
        inherit token;
        owner.name = "Coding agents";
        seats = {
          mair = "ihrachyshka";
          frame = "ihrachyshka";
          mmini = "ihrachyshka";
        };
      };
      kasia = {
        inherit token;
        owner = "kasia";
        seats.mmini = "kasia";
        # Enable after Kasia signs in with vikunja-provision and the token is in SOPS.
        activate = false;
      };
    };
}
