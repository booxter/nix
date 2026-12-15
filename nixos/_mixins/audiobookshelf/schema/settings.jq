$api[0].components.schemas as $schemas |

def object_schema:
  {type: "object", additionalProperties: false, properties: .};

def inferred:
  if . == "true" or . == "false" then {type: "boolean"}
  elif . == "number" then {type: "integer"}
  elif . == "string" then {type: "string"}
  elif . == "array" then {type: "array", items: {type: "string"}}
  else error("Unknown setting default: \(.)")
  end;

def server:
  with_entries(
    .value = (
      if .key == "backupSchedule" then {anyOf: [{enum: [false]}, {type: "string"}]}
      elif .key == "logLevel" then {type: "integer", minimum: 0, maximum: 6}
      elif .key == "homeBookshelfView" or .key == "bookshelfView" then {enum: [0, 1]}
      else .value | inferred
      end
    )
  ) | object_schema;

def oidc:
  # The client secret is injected separately from systemd credentials.
  del(.authOpenIDClientSecret) |
  map_values(
    if . == "null" then {type: ["string", "null"]}
    elif . == "undefined" then {type: "string"}
    else inferred end
  ) | object_schema;

def library:
  with_entries(
    .value = (
      if .key == "markAsFinishedPercentComplete" then
        {type: ["number", "null"], minimum: 0, maximum: 100}
      elif .key == "markAsFinishedTimeRemaining" then
        {type: ["number", "null"], minimum: 0}
      elif .key == "coverAspectRatio" then {enum: [0, 1]}
      else $schemas.librarySettings.properties[.key] // (.value | inferred)
      end
    )
  ) | object_schema;

# The credential contains usernames. The reconciler owns availabilityOption
# and must never send an empty grant, which upstream widens to all admins.
def credential:
  object_schema + {required: keys};

def mail:
  $schemas.EmailSettings.properties |
  del(.id, .testAddress) |
  .port += {minimum: 1, maximum: 65535} |
  .ereaderDevices.items = (
    $schemas.EreaderDeviceObject.properties |
    del(.availabilityOption) |
    .name = $schemas.ereaderName |
    .users.minItems = 1 |
    credential
  ) |
  credential |
  walk(if type == "object" and .type == "string" then del(.nullable) | .minLength = 1 else . end);

{
  version: $version,
  definitions: {
    server: (.server | server),
    library: (.library | library),
    oidc: (.oidc | oidc),
    mail: mail
  }
} |
walk(
  if type == "object" then
    del(.example, .description, .format) |
    if .nullable then .type = [.type, "null"] else . end |
    del(.nullable)
  else . end
)
