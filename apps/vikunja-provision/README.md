# Vikunja provisioning

`vikunja-provision` manages scoped MCP tokens for personal accounts and bots
through Vikunja's v2 API. Use Vikunja 2.7.1 or newer for the
corrected API-token permission checks.

Declarations live in the service host's Nix configuration under
`host.vikunja.clients`. The owner determines project access.

- A username such as `owner = "kasia";` requires that person to sign in.
  The token acts as that user on current and future accessible projects,
  including shared projects. Provisioning leaves project shares untouched.
- A bot definition such as `owner.name = "Coding agents";` grants the bot
  read/write access to the top-level project named `Default`. Create projects
  under `Default` to share them automatically. Keep `Work` outside that tree.

The bot username defaults to `bot-<declaration name>` and the token title to
the declaration name.
Token permission names come from the instance's `/api/v2/routes` endpoint.

The `seats` map names the local user on each receiving host. Users of the
same instance share the MCP connection name (`vikunja-org-agents` for `org`),
but each client has its own SOPS key (`agents/vikunja/org/<client>/authorization`).
The provisioner writes the raw token without printing it or placing it in the
Nix store. Each MCP client adds the `Bearer` prefix.

The flake app generates and bundles the declarations from configured Vikunja
hosts, including each instance's public URL. No separate JSON file is needed.
Reconcile a declaration by host and client name:

```sh
nix run .#vikunja-provision -- org agents
```

The command prints a login URL on stderr. Open it in a browser on the same
machine, sign in through your normal Vikunja SSO, and return to the terminal.
For bot declarations, the signed-in user must own the bot and administer
projects whose sharing changes. OAuth authorization uses PKCE and a temporary
loopback callback listener. The user-session and refresh tokens
are not saved. An existing raw user-session JWT can instead be supplied with
`--session-token-file`; the file must be accessible only by its owner. A `tk_`
API token cannot manage bots or mint credentials.

The command reads Vikunja and checks SOPS access for every seat before
provisioning writes begin; allow the usual age or Secure Enclave approval
prompts. For bots it also reconciles the account and direct share on `Default`.
The command prints a JSON list of changes without secrets.
Other shares, bots, and unrelated tokens are preserved.
Moving a project out of `Default` leaves any direct shares on it intact.

The server, owner ID, token ID, raw token, and pending rotation state are stored
together as encrypted JSON at `agents/vikunja/org/<client>/credentials` in `org`'s
SOPS file. This record belongs to the service host, independently of which seats
are selected. Decrypted values stay in memory; no local credential file is
needed. An empty lock file in the temporary directory serializes local runs for
the same server and owner. Run provisioning from only one machine at a time.

The token is also written to each declared seat's encrypted file
through the repository's SOPS library. Matching values are left unchanged.
Writes are sequential and stop at the first failure, reporting which seats are
complete and which remain.

Run the app from this checkout. Review and commit the changed encrypted files,
then deploy the selected seats normally to activate their MCP configuration.
The app does not push or deploy. Removing a seat stops managing its configuration
and secret; it does not erase an earlier secret or revoke a copied shared token.

Repeat runs preserve the token. To change its title, permissions, or expiry,
or to replace lost/revoked credentials, run with `--rotate-token`.
Rotation saves the replacement in the encrypted record, updates all selected
SOPS files, and only then revokes the previous token. Activate the updated seats
to load the new token. If distribution or revocation fails, the encrypted record
retains the pending rotation: rerun without `--rotate-token` to resume
using the saved replacement. A second rotation is refused while one is pending.
If the initial SOPS save fails, the app attempts to revoke the newly issued token
and keeps the previous credentials. Unrelated duplicate token titles are
rejected rather than choosing a token to revoke.

API writes are not transactional across endpoints. A failed run may leave a
created bot or updated shares; a later run reads those resources and resumes.
Keep the encrypted state and seat files together when committing or transferring
changes to another checkout.

Protocol references: [bot accounts](https://vikunja.io/docs/bot-users/),
[API v2](https://vikunja.io/docs/api-v2/), and
[Vikunja's loopback OAuth flow](https://github.com/go-vikunja/vikunja/blob/v2.7.1/veans/internal/auth/oauth.go).
