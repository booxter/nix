from collections.abc import Mapping
from dataclasses import fields
from inspect import signature

from config_reconcile import Object
from houndarr.repositories.instances import InstanceInsert  # type: ignore[import-untyped]
from houndarr.services import instance_validation, time_window  # type: ignore[import-untyped]


def validate_controls(settings: Object, current: Object) -> None:
    # A partial change can depend on another field. Only use creation defaults
    # where there is no stored value, and never include them in the patch.
    effective = {field.name: field.default for field in fields(InstanceInsert)}
    effective.update(current)
    effective.update(settings)
    for validate in (
        instance_validation.validate_missing_controls,
        instance_validation.validate_cutoff_controls,
        instance_validation.validate_upgrade_controls,
    ):
        names = signature(validate).parameters
        if settings.keys().isdisjoint(names):
            continue
        if error := validate(**{name: effective[name] for name in names}):
            raise ValueError(error)

    if "missing_hot_retry_window_hrs" in settings or "missing_hot_retry_interval_hrs" in settings:
        error = instance_validation.validate_missing_hot_retry_controls(
            effective["missing_hot_retry_window_hrs"], effective["missing_hot_retry_interval_hrs"]
        )
        if error:
            raise ValueError(error)


def managed_settings(
    settings: Mapping[str, str | int | bool | list[str]], current: Object
) -> Object:
    result: Object = {}
    for name, value in settings.items():
        if isinstance(value, list):
            if any("," in label or not label.strip() for label in value):
                raise ValueError(f"{name} requires nonempty labels without commas")
            error, labels = instance_validation.validate_tag_filter(
                ",".join(value), field_label=name
            )
            if error:
                raise ValueError(error)
            result[name] = labels
        elif name == "allowed_time_window":
            if error := time_window.validate_allowed_time_window(value):
                raise ValueError(error)
            result[name] = time_window.format_ranges(time_window.parse_time_window(value))
        else:
            result[name] = value

    validate_controls(result, current)
    return result
