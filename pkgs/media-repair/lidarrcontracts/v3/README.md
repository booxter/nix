# Lidarr repair protocol version 3

The controller supplies the planner with the selected Lidarr album and its
releases and tracks, content-derived evidence for every materialized audio
artifact, and Lidarr's own manual-import assessment of those artifacts.

The v3 action keeps its original name for saved decisions. Its track IDs
include missing tracks and individually verified upgrades on one release.
An existing track requires the exact artifact assessed for that track.
A decision may leave other tracks unresolved. Paths, download IDs, import quality, commands, and
other host details remain controller-local. The controller validates the
mapping against the advertised capability and current Lidarr state before it
can execute an explicit manual-import command.

Artifact IDs are compact, case-local handles. They join artifacts,
assessments, capabilities, and decisions without making the planner repeat
content hashes. The separate artifact fingerprint carries content identity and
is revalidated by the controller.

`case_id` is `sha256:` followed by the lowercase SHA-256 digest of the RFC 8785
canonical JSON representation after removing `case_id` and `observed_at`.
