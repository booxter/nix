def normalize:
  if .allOf then
    if (.allOf | length) != 1 then
      error("unsupported composition")
    else
      .allOf[0] | normalize
    end
  elif .["$ref"] then {"$ref": (.["$ref"] | sub("^#/components/schemas/"; "#/definitions/"))}
  elif .enum then {enum}
  elif .properties then
    {type, properties: (.properties | with_entries(
      select(.value.readOnly != true) | .value |= normalize
    ))}
  elif .items then {type, items: (.items | normalize)}
  elif .type then {type}
  else error("unknown schema: \(.)") end;

# A model may reference itself through a list of nested items.
def definitions($models; $roots):
  def collect($name):
    if has($name) then
      .
    else
      ($models[$name] | normalize) as $model |
      .[$name] = $model |
      reduce ($model | .. | objects | .["$ref"]? // empty) as $ref
        (.; collect($ref | split("/")[-1]))
    end;
  reduce $roots[] as $name ({}; collect($name));
