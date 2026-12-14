import sys

from config_reconcile import Object

from .api import Api, indexed, record
from .model import Manifest, Schema, identity
from .providers import private


def export_resource(
    route: str, name: str, current: Object, properties: dict[str, Object]
) -> Object:
    # Provider URLs, cookies and scripts can contain credentials even when
    # the API calls them normal text. Export only known non-secret options.
    result: Object = {
        k: value
        for k, value in current.items()
        if k in properties
        and (isinstance(value, (bool, int, float)) or k in {"implementation", "syncLevel"})
    }
    if "fields" in current:
        fields: Object = {}
        for key, field in indexed(current["fields"], "name").items():
            value = field.get("value")
            if private(field):
                print(f"Credential omitted: {route}/{name}.{key}", file=sys.stderr)
            elif (
                key in {"port", "useSsl", "movieCategory", "tvCategory", "musicCategory"}
                and value is not None
            ):
                fields[key] = value
        result["fields"] = fields
    if "formatItems" in current:
        result["scores"] = {
            key: item["score"] for key, item in indexed(current["formatItems"], "name").items()
        }
    return result


def export_config(api: Api, schema: Schema, *, omit: frozenset[str] = frozenset()) -> Manifest:
    config = Manifest()
    for route in schema.resources:
        if route in omit:
            continue
        current = api.get(route)
        properties = schema.properties(route)
        if route.startswith("config/"):
            config.settings[route.removeprefix("config/")] = {
                k: value
                for k, value in record(current).items()
                if k in properties
                and k not in {"scriptImportPath", "metadataSource"}
                and value is not None
            }
        else:
            config.resources[route] = {
                name: export_resource(route, name, item, properties)
                for name, item in indexed(current, identity(route)).items()
            }
    return config
