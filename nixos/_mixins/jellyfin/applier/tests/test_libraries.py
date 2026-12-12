from urllib.parse import parse_qs, urlsplit

import pytest
from config_reconcile import Object
from jellyfin_config.libraries import Library, reconcile_libraries
from pydantic import JsonValue


class Server:
    def __init__(self) -> None:
        self.folders: list[JsonValue] = []

    def get(self, path: str) -> JsonValue:
        return self.folders

    def post(self, path: str, body: Object) -> JsonValue:
        query = parse_qs(urlsplit(path).query)
        if query:
            self.folders.append(
                {
                    "Name": query["name"][0],
                    "ItemId": "1",
                    "CollectionType": query["collectionType"][0],
                    **body,
                }
            )
        else:
            folder = self.folders[0]
            assert isinstance(folder, dict)
            folder.update(body)
        return None


def test_create_and_update() -> None:
    api = Server()
    library = Library(
        name="Films & TV",
        collectionType="movies",
        libraryOptions={"TypeOptions": [{"Type": "Movie", "ImageOptions": []}]},
    )
    assert reconcile_libraries(api, [library], check=True) == [library.name]
    assert not api.folders
    reconcile_libraries(api, [library], check=False)
    library.libraryOptions = {"TypeOptions": [{"Type": "Movie", "MetadataFetchers": []}]}
    reconcile_libraries(api, [library], check=False)
    assert reconcile_libraries(api, [library], check=True) == []
    folder = api.folders[0]
    assert isinstance(folder, dict)
    assert folder["LibraryOptions"] == {
        "TypeOptions": [{"Type": "Movie", "ImageOptions": [], "MetadataFetchers": []}]
    }
    library.collectionType = "music"
    with pytest.raises(ValueError, match="collection type"):
        reconcile_libraries(api, [library], check=False)
