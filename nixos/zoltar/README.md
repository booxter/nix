# Zoltar operations

Use `ssh zoltar` from the home LAN with an operator ticket. Keep agent
forwarding disabled. Inspect the Agent Workstations dashboard first.

## Diagnose

- If polling stalls, check `systemctl status workstation-tunnel`, DNS,
  clock sync, outbound HTTPS and the tunnel registration. Check readiness
  locally with `curl -fsS http://127.0.0.1:8080/readyz`. An idle tunnel
  still polls. Readiness alone cannot confirm plugin access.
- If local checks fail, inspect `systemctl status workstation-probe.timer`
  and run `sudo systemctl start workstation-probe`. Inspect the textfile
  under `/var/lib/prometheus-node-exporter-textfile/workstation-probe`.
  Check the MCP service, workspace permissions and Nix daemon separately.
- For queue pressure, distinguish the tunnel dispatcher from Pueue.
  Inspect jobs privately with
  `sudo -Hu zoltar pueue -c /etc/workstation-pueue.yml status`.
  Compare request IDs before retrying work. Job arguments and output
  may contain sensitive data.

## Disconnect and recover

For emergency disconnection, revoke the runtime key in the tunnel
control plane. On the guest run
`sudo systemctl stop workstation-tunnel workstation-mcp`.
SSH and monitoring remain available. Services can restart on reboot and
queued jobs continue. Stop `workstation-jobs` as well if work is suspect.
For a compromised guest, disconnect its NIC in Proxmox and use the console.

Check `df -h / /var/lib/workstation-jobs/task_logs`. Preserve unpushed
checkouts, scratch files and queue receipts. Use the repository Nix GC
schedule for store pressure. For logs, inspect completed jobs and remove
only reviewed IDs. Replace `ID` with the numeric Pueue task ID.

```sh
sudo -Hu zoltar flock /var/lib/workstation-jobs/queue.lock \
  pueue -c /etc/workstation-pueue.yml remove ID
```

After approval, replace the revoked key through the host SOPS workflow.
Use a reviewed revision and the repository deployment app for recovery.
Review the diff before rolling back, especially network policy and keys.
For suspected compromise rebuild from trusted inputs, then restore only
reviewed work. Start services only after verifying isolation
and the new credential. Repeat the [private plugin test](../../pkgs/workstation-mcp/README.md#private-plugin-smoke-test).

## Preserve a checkout

Keep the canonical repository outside the guest. Before rebuilding,
record its base revision and review `git status --short`. From a trusted
operator session, collect `git diff --binary BASE -- path/to/file` for
reviewed source paths only. Use the last revision available outside
the guest as `BASE` so local commits are included. Review untracked files
individually. Exclude credentials, environment files and command logs.

Keep the reviewed patch outside the guest. Clone the canonical repository
at the recorded base, run `git apply --check` and then `git apply` in that
fresh checkout. Compare the recovered diff before discarding the original.
