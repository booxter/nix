from pydantic import JsonValue

type Object = dict[str, JsonValue]


def difference(current: Object, desired: Object) -> Object:
    changed: Object = {}
    for field, value in desired.items():
        previous = current.get(field)
        if isinstance(value, dict):
            children = difference(previous if isinstance(previous, dict) else {}, value)
            if children:
                changed[field] = children
        elif field not in current or previous != value:
            changed[field] = value
    return changed


def overlay(current: Object, changed: Object) -> Object:
    result = current.copy()
    for field, value in changed.items():
        previous = result.get(field)
        if isinstance(previous, dict) and isinstance(value, dict):
            result[field] = overlay(previous, value)
        else:
            result[field] = value
    return result
