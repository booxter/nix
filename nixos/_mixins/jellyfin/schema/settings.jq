def normalize:
  if .allOf then
    if (.allOf | length) != 1 then error("unsupported composition") else .allOf[0] | normalize end
  elif .["$ref"] then {"$ref": (.["$ref"] | sub("^#/components/schemas/"; "#/definitions/"))}
  elif .enum then {enum}
  elif .properties then {type, properties: (.properties | with_entries(select(.value.readOnly != true) | .value |= normalize))}
  elif .items then {type, items: (.items | normalize)}
  elif .type then {type}
  else error("unknown schema: \(.)") end;

.components.schemas as $models |
def reachable:
  . as $name | $name,
  ($models[$name] | normalize | .. | objects | .["$ref"]? // empty |
    split("/")[-1] | reachable);

[$resources[0][].model, "LibraryOptions", "CollectionTypeOptions", "UserConfiguration", "UserPolicy"]
| map(reachable) | unique
| map({key: ., value: ($models[.] | normalize)}) | from_entries
