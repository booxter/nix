from copy import deepcopy
from functools import cached_property

from config_reconcile import Object
from pydantic import JsonValue

from .api import Api, indexed, record, rows


class Profiles:
    def __init__(self, api: Api):
        self.api = api

    @cached_property
    def template(self) -> Object:
        return record(self.api.get("qualityprofile/schema"))

    @cached_property
    def specifications(self) -> dict[str, Object]:
        return indexed(self.api.get("customformat/schema"), "implementation")

    @cached_property
    def languages(self) -> dict[str, Object]:
        fields = indexed(self.specifications["LanguageSpecification"]["fields"], "name")
        return indexed(fields["value"]["selectOptions"], "name")

    def language(self, name: JsonValue) -> JsonValue:
        if not isinstance(name, str) or name not in self.languages:
            raise ValueError(f"Unknown language: {name}")
        return self.languages[name]["value"]

    def resolve(self, desired: Object) -> None:
        if "language" in desired:
            name = desired["language"]
            desired["language"] = {"id": self.language(name), "name": name}
        if "items" not in desired and "cutoff" not in desired:
            return

        choices = {
            str(record(item.get("quality") or item)["name"]): item
            for item in rows(self.template["items"])
        }
        if "cutoff" in desired:
            cutoff = str(desired["cutoff"])
            if cutoff not in choices:
                raise ValueError(f"Unknown cutoff: {cutoff}")
            item = choices[cutoff]
            desired["cutoff"] = record(item.get("quality") or item)["id"]

        if "items" not in desired:
            return

        ordered: list[JsonValue] = []
        for entry in rows(desired["items"]):
            name = str(entry["name"])
            if name not in choices:
                raise ValueError(f"Unknown or duplicate quality: {name}")
            item = deepcopy(choices.pop(name))
            item["allowed"] = entry["allowed"]
            for member in rows(item["items"]):
                member["allowed"] = entry["allowed"]
            ordered.append(item)
        if choices:
            raise ValueError(f"Missing qualities: {', '.join(choices)}")
        desired["items"] = ordered

    def rules(self, current: Object, desired: Object) -> None:
        specs = indexed(current.get("specifications"), "name")
        for name, value in desired.items():
            update = record(value).copy()
            implementation = update.get("implementation")
            if name not in specs or (
                implementation and specs[name].get("implementation") != implementation
            ):
                if not isinstance(implementation, str) or implementation not in self.specifications:
                    raise ValueError(f"Unknown specification: {name}")
                specs[name] = deepcopy(self.specifications[implementation])
                specs[name]["name"] = name
            spec = specs[name]
            fields = indexed(spec.get("fields"), "name")
            for field, setting in record(update.pop("fields", {})).items():
                if field not in fields:
                    raise ValueError(f"Unknown specification field: {field}")
                if implementation == "LanguageSpecification" and field == "value":
                    fields[field]["value"] = self.language(setting)
                else:
                    fields[field]["value"] = setting
            spec.update(update)
        current["specifications"] = list(specs.values())
