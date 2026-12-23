from itertools import combinations, product

from maintenance_planner.models import Fleet, minutes
from maintenance_planner.solver import Infeasible, solve


def reference(lengths: tuple[int, ...], exclusive: tuple[bool, ...], ordered: bool) -> int | None:
    """Enumerate every minute placement in a four-minute window on shared storage."""
    choices = [range(5 - length) for length in lengths]
    best = None
    for starts in product(*choices):
        if ordered and starts[0] + lengths[0] > starts[1]:
            continue
        occupied = [
            set(range(start, start + length)) for start, length in zip(starts, lengths, strict=True)
        ]
        collisions = [
            (a, b) for a, b in combinations(range(len(lengths)), 2) if occupied[a] & occupied[b]
        ]
        if any(exclusive[a] or exclusive[b] for a, b in collisions):
            continue
        if best is None or len(collisions) < best:
            best = len(collisions)
    return best


def test_small_fleets() -> None:
    for lengths, exclusive, ordered in product(
        product((1, 2, 3), repeat=3), product((False, True), repeat=3), (False, True)
    ):
        jobs = {
            str(index): {
                "window": "night",
                "durationMinutes": 1,
                "recoveryMinutes": length - 1,
                "resources": {"hosts": {"storage": "exclusive" if exclusive[index] else "shared"}},
                "after": ["0"] if ordered and index == 1 else [],
            }
            for index, length in enumerate(lengths)
        }
        fleet = Fleet.model_validate(
            {
                "windows": {"night": {"start": "00:00", "end": "00:04"}},
                "hosts": {"client": jobs, "storage": {}},
            }
        )
        expected = reference(lengths, exclusive, ordered)
        try:
            result = solve(fleet)["client"]
        except Infeasible:
            assert expected is None, fleet
            continue

        starts = [minutes(result[name].calendar) for name in jobs]
        collisions = sum(
            starts[a] < starts[b] + lengths[b] and starts[b] < starts[a] + lengths[a]
            for a, b in combinations(range(3), 2)
        )
        assert collisions == expected, (fleet, result)
