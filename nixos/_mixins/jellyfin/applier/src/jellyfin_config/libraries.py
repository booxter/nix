from urllib.parse import urlencode

from config_reconcile import Object, overlay
from pydantic import BaseModel, Field, TypeAdapter

from .api import Api, as_object

FOLDERS = "/Library/VirtualFolders"


class Library(BaseModel):
    name: str
    collectionType: str
    libraryOptions: Object


class Folder(BaseModel):
    name: str = Field(alias="Name")
    id: str = Field(alias="ItemId")
    kind: str | None = Field(alias="CollectionType")
    options: Object = Field(alias="LibraryOptions")


def folders(api: Api) -> dict[str, Folder]:
    result: dict[str, Folder] = {}
    for folder in TypeAdapter(list[Folder]).validate_python(api.get(FOLDERS)):
        if folder.name in result:
            raise ValueError(f"Ambiguous library: {folder.name}")
        result[folder.name] = folder
    return result


def updated_options(current: Object, desired: Object) -> Object:
    updated = overlay(current, desired)
    # Jellyfin fills in defaults for each media type. Match by type so that
    # editing one provider list preserves other options through reordering.
    previous = current.get("TypeOptions")
    types = desired.get("TypeOptions")
    if isinstance(previous, list) and isinstance(types, list):
        by_type = {str(item["Type"]): item for item in map(as_object, previous)}
        updated["TypeOptions"] = [
            overlay(by_type.get(str(item["Type"]), {}), item) for item in map(as_object, types)
        ]
    return updated


def reconcile_libraries(api: Api, libraries: list[Library], *, check: bool) -> list[str]:
    if not libraries:
        return []

    current = folders(api)
    pending = []
    for library in libraries:
        folder = current.get(library.name)
        if folder and folder.kind != library.collectionType:
            raise ValueError(f"Cannot change collection type of {library.name}")

    for library in libraries:
        folder = current.get(library.name)
        if folder:
            options = updated_options(folder.options, library.libraryOptions)
            if options == folder.options:
                continue
            path = f"{FOLDERS}/LibraryOptions"
            body: Object = {"Id": folder.id, "LibraryOptions": options}
        else:
            query = urlencode(
                {
                    "name": library.name,
                    "collectionType": library.collectionType,
                    "refreshLibrary": "true",
                }
            )
            path = f"{FOLDERS}?{query}"
            body = {"LibraryOptions": library.libraryOptions}

        pending.append(library.name)
        if not check:
            api.post(path, body)

    if pending and not check and reconcile_libraries(api, libraries, check=True):
        raise ValueError("Library settings differ after reconciliation")
    return pending
