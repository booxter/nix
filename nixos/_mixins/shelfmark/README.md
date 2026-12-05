# Shelfmark

`services.shelfmark.declarative` reconciles explicitly declared settings through
Shelfmark's API at startup and every 15 minutes. Settings are grouped by tab and
use upstream names. Omitted or null settings remain unmanaged; explicit empty
values are applied. Changes made through the UI to managed settings are reverted.

Keep startup and authentication settings in the service environment. A setting
must have one owner: environment-controlled settings cannot also be applied
through the API.

Use `secretFiles` for credentials, including JSON files for structured settings
containing secrets. The applier never logs values. For write-only password fields,
it remembers successful writes locally and reapplies changed declarations. The
API cannot reveal later password changes made through the UI; keep those secrets
in the service environment when continuous enforcement is needed.

Run `nix run .#update-shelfmark-schema` after updating Shelfmark. The exporter uses
the packaged source and patches. CI checks schema freshness, generates Python
models, and tests reconciliation against a real Shelfmark service in a NixOS VM.
