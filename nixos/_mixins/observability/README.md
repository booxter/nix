# Telemetry ingestion

Deploy the receiver first. Keep the original HTTPS routes available
through the migration. Verify a test push and local query for each
dedicated listener, then move one NixOS and one Darwin Alloy writer.
Check retries, rejected requests and freshness before moving the rest of
the home realm. Move trace producers listed in the telemetry inventory
after verifying OTLP delivery. Roll back a writer to the previous
generation if delivery stalls. Retire shared routes only after accounting
for remaining callers.

The existing observability client leaves identify the service and host.
Renew them with the fleet PKI workflow and deploy the updated SOPS
material before expiry. The receiver checks the CA, validity and allowed
subject on each new TLS connection. Labels inside a batch remain producer
claims. Do not use them to authorize access or attribute security events.

Each listener accepts up to 4 MiB per request and 10 requests per second
per certificate subject, with a burst of 40 excess requests. Renewal
shares the same allowance. A 429 indicates throttling. A 413 requires
smaller batches. These limits apply to wire traffic. Compressed data can
expand further at the receiver.
