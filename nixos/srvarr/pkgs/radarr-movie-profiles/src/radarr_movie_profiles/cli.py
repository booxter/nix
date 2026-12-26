import argparse
import sys
from collections.abc import Iterator
from itertools import chain
from pathlib import Path
from typing import Protocol

import httpx
import ijson  # type: ignore[import-untyped]
from pydantic import BaseModel, StrictInt, TypeAdapter


class Profile(BaseModel):
    id: StrictInt
    name: str


class Movie(BaseModel):
    id: StrictInt
    path: Path
    qualityProfileId: StrictInt


class Radarr(Protocol):
    def profiles(self) -> list[Profile]: ...
    def movies(self) -> Iterator[Movie]: ...
    def assign(self, profile: int, movies: list[int]) -> None: ...


class Client:
    def __init__(self, http: httpx.Client) -> None:
        self.http = http

    def profiles(self) -> list[Profile]:
        response = self.http.get("qualityprofile").raise_for_status()
        return TypeAdapter(list[Profile]).validate_json(response.content)

    def movies(self) -> Iterator[Movie]:
        with self.http.stream("GET", "movie") as response:
            response.raise_for_status()
            # The native item parser also accepts objects, which could silently
            # look like an empty library. Require an array before handing it off.
            chunks = response.iter_bytes(chunk_size=64 * 1024)
            first = next((chunk for chunk in chunks if chunk.strip()), b"")
            if not first.lstrip().startswith(b"["):
                raise ValueError("Expected a Radarr movie list")

            stream = ijson.from_iter(chain((first,), chunks))
            try:
                for item in ijson.items(stream, "item"):
                    yield Movie.model_validate(item)
            except ijson.JSONError:
                raise ValueError("Invalid Radarr movie list") from None

    def assign(self, profile: int, movies: list[int]) -> None:
        self.http.put(
            "movie/editor", json={"movieIds": movies, "qualityProfileId": profile}
        ).raise_for_status()


def changes(api: Radarr, root: Path) -> dict[int, list[int]]:
    profiles = api.profiles()
    ids = {profile.name: profile.id for profile in profiles}
    if len(ids) != len(profiles):
        raise ValueError("Ambiguous Radarr quality profiles")

    # Leave explicit choices such as Russian Audio alone.
    family = {ids[f"Default {suffix}"]: ids[f"Family {suffix}"] for suffix in ("HD", "HD or Worse")}
    defaults = {dst: src for src, dst in family.items()}
    result: dict[int, list[int]] = {}
    for movie in api.movies():
        variants = family if movie.path.is_relative_to(root) else defaults
        profile = variants.get(movie.qualityProfileId)
        if profile is not None:
            result.setdefault(profile, []).append(movie.id)
    return result


def reconcile(api: Radarr, root: Path, *, check: bool) -> int:
    # Validate the entire movie stream before making any assignments.
    pending = changes(api, root)
    if not check:
        for profile, movies in pending.items():
            api.assign(profile, movies)
        if pending and changes(api, root):
            raise ValueError("Movie profile assignments did not converge")
    return sum(map(len, pending.values()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--api-key-file", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    try:
        with httpx.Client(
            base_url=args.url,
            headers={"X-Api-Key": args.api_key_file.read_text().strip()},
            timeout=60,
            trust_env=False,
        ) as http:
            count = reconcile(Client(http), args.root, check=args.check)
    except (KeyError, ValueError, OSError, httpx.HTTPError) as error:
        print(f"Cannot reconcile Radarr movie profiles: {error}", file=sys.stderr)
        return 1
    if count:
        print(f"{count} movie profile changes")
    return 2 if args.check and count else 0
