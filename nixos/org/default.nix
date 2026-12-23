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

  host.vikunja.bots.agents = {
    displayName = "Coding agents";
    seats = [
      "mair"
      "frame"
      "mmini"
    ];
    token = {
      expiresAt = "2027-11-01T00:00:00Z";
      permissions = {
        mcp = [ "access" ];
        projects = [
          "read_all"
          "read_one"
          "views_buckets"
          "views_buckets_create"
          "views_buckets_update"
          "views_buckets_delete"
          "views_buckets_tasks"
          "views_buckets_tasks_update"
        ];
        tasks = [
          "read_all"
          "read_one"
          "create"
          "update"
          "delete"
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
          "create"
          "update"
          "delete"
        ];
        tasks_labels = [
          "create"
          "delete"
        ];
        tasks_relations = [
          "create"
          "delete"
        ];
      };
    };
  };
}
