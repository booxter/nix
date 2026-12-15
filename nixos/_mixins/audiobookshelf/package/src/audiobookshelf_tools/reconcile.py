from __future__ import annotations

from pathlib import Path
from typing import cast

from config_reconcile import Object, difference

from .api import AudiobookshelfApi, AudiobookshelfError
from .models import CurrentLibrary, DesiredLibrary, MailSettings, ReconcileSettings
from .systemd import UnitRestarter


class MissingDeviceUser(AudiobookshelfError):
    """SSO accounts are created on first login."""


class LibraryConflict(AudiobookshelfError):
    pass


def read_secret(path: Path) -> str:
    return path.read_text(encoding="utf-8").rstrip("\r\n")


def read_settings(path: Path) -> ReconcileSettings:
    try:
        return ReconcileSettings.model_validate_json(path.read_bytes())
    except ValueError as error:
        raise AudiobookshelfError(f"Invalid Audiobookshelf configuration: {error}") from error


def reconcile_oidc(
    api: AudiobookshelfApi,
    settings: Object,
    client_secret: str,
    restarter: UnitRestarter,
    restart_unit: str,
) -> bool:
    desired = {**settings, "authOpenIDClientSecret": client_secret}
    changed = difference(api.auth_settings().root, desired)
    if not changed:
        return False

    api.update_auth_settings(changed)
    restarter.try_restart(restart_unit)
    if difference(api.auth_settings().root, desired):
        raise AudiobookshelfError("Audiobookshelf did not apply the requested auth settings")
    return True


def reconcile_settings(api: AudiobookshelfApi, desired: Object) -> bool:
    if not desired:
        return False

    changed = difference(api.settings().root, desired)
    if not changed:
        return False

    api.update_settings(changed)
    if difference(api.settings().root, desired):
        raise AudiobookshelfError("Audiobookshelf did not apply the requested server settings")
    return True


def reconcile_mail(api: AudiobookshelfApi, mail: MailSettings) -> bool:
    users = api.users().users
    by_name = {user.username: user.id for user in users}
    if len(by_name) != len(users):
        raise AudiobookshelfError("Ambiguous Audiobookshelf usernames")

    # The API replaces the entire device list. Resolve every grant before writing.
    desired = mail.root.copy()
    devices = cast(list[Object], desired["ereaderDevices"])
    try:
        desired["ereaderDevices"] = [
            {
                **device,
                "availabilityOption": "specificUsers",
                "users": [by_name[name] for name in cast(list[str], device["users"])],
            }
            for device in devices
        ]
    except KeyError:
        raise MissingDeviceUser("An e-reader user does not exist in Audiobookshelf") from None

    changed = difference(api.email_settings().root, desired)
    if not changed:
        return False

    api.update_email_settings(changed)
    if difference(api.email_settings().root, desired):
        raise AudiobookshelfError("Audiobookshelf did not apply the requested email settings")
    return True


def find_library(
    desired: DesiredLibrary, current: tuple[CurrentLibrary, ...]
) -> CurrentLibrary | None:
    path_matches = [
        library
        for library in current
        if any(folder.full_path == desired.path for folder in library.folders)
    ]
    if len(path_matches) > 1:
        raise LibraryConflict(f"multiple Audiobookshelf libraries use {desired.path}")
    if path_matches:
        return path_matches[0]
    if any(library.name == desired.name for library in current):
        raise LibraryConflict(
            f"Audiobookshelf library name {desired.name!r} already uses a different path"
        )
    return None


def library_changes(current: CurrentLibrary, desired: DesiredLibrary) -> Object:
    return difference(current.model_dump(mode="json", by_alias=True), desired.safe_update_payload())


def reconcile_libraries(api: AudiobookshelfApi, desired: tuple[DesiredLibrary, ...]) -> int:
    paths = [library.path for library in desired]
    names = [library.name for library in desired]
    if len(paths) != len(set(paths)):
        raise LibraryConflict("desired Audiobookshelf library paths must be unique")
    if len(names) != len(set(names)):
        raise LibraryConflict("desired Audiobookshelf library names must be unique")
    current = api.libraries().libraries
    changed = 0
    for library in desired:
        existing = find_library(library, current)
        if existing is None:
            api.create_library(library.creation_payload())
            changed += 1
            continue
        if existing.media_type != library.media_type:
            raise LibraryConflict(
                f"Audiobookshelf library at {library.path} has media type {existing.media_type!r}"
            )
        patch = library_changes(existing, library)
        if patch:
            api.update_library(existing.id, patch)
            changed += 1
    if changed:
        refreshed = api.libraries().libraries
        for library in desired:
            saved = find_library(library, refreshed)
            if saved is None or library_changes(saved, library):
                raise AudiobookshelfError(
                    "Audiobookshelf did not apply the requested library settings"
                )
    return changed


def reconcile(
    api: AudiobookshelfApi,
    settings: ReconcileSettings,
    client_secret: str,
    restarter: UnitRestarter,
    restart_unit: str,
) -> tuple[bool, bool, int]:
    oidc_changed = reconcile_oidc(
        api,
        settings.oidc,
        client_secret,
        restarter,
        restart_unit,
    )
    settings_changed = reconcile_settings(api, settings.settings)
    libraries_changed = reconcile_libraries(api, settings.libraries)
    return oidc_changed, settings_changed, libraries_changed
