def object_schema:
  {type: "object", additionalProperties: false, properties: .};

def infer:
  if type == "object" then map_values(infer) | object_schema
  elif type == "number" then {type: "integer"}
  elif type == "boolean" or type == "string" then {type: type}
  else error("Unsupported Aurral default: \(type)")
  end;

# The URL and password come from the local Lidarr service. Only expose
# non-secret plugin fields that the operator can set independently.
def lidarr:
  $plugin[0].settings |
  if (map(select(.required).key) | sort) != ["apiKey", "url"] then
    error("Lidarr required settings changed")
  else
    map(select(.key != "url" and .type != "password") |
      {key, value: {type: (if .type == "text" then "string" else .type end)}}) |
    from_entries | object_schema
  end;

.tiers as $tiers |
{
  settings: ({
    security: (.security | infer),
    integrations: ({
      ytdlp: (.integrations.ytdlp | infer),
      ticketmaster: (.integrations.ticketmaster | del(.apiKey) | infer)
    } | object_schema),
    qualityProfile: (
      .qualityProfile | del(.enabled, .order) | infer |
      .properties.cutoff = {enum: $tiers} |
      .properties.intervalDays += {minimum: 1, maximum: 365} |
      .properties.enabled = {type: "array", items: {enum: $tiers}} |
      .properties.order = .properties.enabled
    )
  } | object_schema),
  lidarr: lidarr
} | object_schema
