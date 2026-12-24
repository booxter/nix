import pytest
from letterboxd_sync.letterboxd import Preview
from letterboxd_sync.models import SyncError
from letterboxd_sync.state import State
from letterboxd_sync.sync import sync


class Destination:
    def __init__(self, fail_after=None, unmatched=()):
        self.watched = set()
        self.fail_after = fail_after
        self.unmatched = set(unmatched)

    def preview(self, imdb_ids):
        accepted = tuple(imdb_id for imdb_id in imdb_ids if imdb_id not in self.unmatched)
        return Preview(accepted, "test-token", accepted)

    def confirm(self, preview):
        assert preview.imdb_ids
        if self.fail_after is not None and len(self.watched) >= self.fail_after:
            raise SyncError("Import failed")
        self.watched.update(preview.imdb_ids)


@pytest.mark.parametrize("dry_run", [False, True])
def test_unmatched_movies_do_not_block_later_batches(state, dry_run, capsys):
    movies = {f"tt{index:03d}" for index in range(55)}
    unmatched = {f"tt{index:03d}" for index in range(26)}
    destination = Destination(unmatched=unmatched)

    assert sync(movies, state, destination, dry_run=dry_run) == 29

    output = capsys.readouterr().out
    assert "29/55 movies" in output
    assert "Warning: no Letterboxd match for 26 movies" in output
    assert destination.watched == (set() if dry_run else movies - unmatched)
    assert set(state.pending(movies)) == (movies if dry_run else set())


def test_all_unmatched_movies_are_a_successful_noop(state, capsys):
    destination = Destination(unmatched={"tt1"})

    assert sync({"tt1"}, state, destination, dry_run=False) == 0
    assert destination.watched == set()
    assert state.pending({"tt1"}) == ()
    assert "Warning: no Letterboxd match for 1 movies: tt1" in capsys.readouterr().out


def test_unmatched_movies_retry_weekly_without_delaying_new_movies(tmp_path):
    now = 0
    week = 7 * 86400
    state = State(tmp_path, "example", clock=lambda: now)
    destination = Destination(unmatched={"tt1"})
    try:
        assert sync({"tt1"}, state, destination, dry_run=False) == 0
        now = week
        assert state.pending({"tt1"}) == ("tt1",)
        assert sync({"tt1"}, state, destination, dry_run=False) == 0

        destination.unmatched.clear()
        now = 2 * week - 1
        movies = {"tt1", "tt2"}
        assert sync(movies, state, destination, dry_run=False) == 1
        assert destination.watched == {"tt2"}
        now += 1
        assert sync(movies, state, destination, dry_run=False) == 1
        assert destination.watched == movies
        now += week
        assert state.pending(movies) == ()
    finally:
        state.close()


def test_failed_confirmation_does_not_checkpoint_the_batch(state):
    destination = Destination(fail_after=0, unmatched={"tt1"})
    movies = {"tt1", "tt2"}
    with pytest.raises(SyncError):
        sync(movies, state, destination, dry_run=False)
    assert set(state.pending(movies)) == movies


@pytest.fixture
def state(tmp_path):
    state = State(tmp_path, "example")
    try:
        yield state
    finally:
        state.close()


def test_sync_only_adds_movies_missing_from_checkpoint(state):
    destination = Destination()
    movies = {f"tt{index}" for index in range(53)}

    assert sync(movies, state, destination, dry_run=False) == 53
    assert destination.watched == movies
    assert sync(movies, state, destination, dry_run=False) == 0
    assert sync(movies | {"tt1234"}, state, destination, dry_run=False) == 1


def test_dry_run_neither_imports_nor_checkpoints(state):
    destination = Destination()

    assert sync({"tt1"}, state, destination, dry_run=True) == 1
    assert destination.watched == set()
    assert state.pending({"tt1"}) == ("tt1",)


@pytest.mark.parametrize("fail_after", [0, 25])
def test_retry_resumes_after_last_successful_batch(state, fail_after):
    movies = {f"tt{index:03d}" for index in range(30)}
    destination = Destination(fail_after=fail_after)

    with pytest.raises(SyncError):
        sync(movies, state, destination, dry_run=False)

    assert len(destination.watched) == fail_after
    assert len(state.pending(movies)) == 30 - fail_after

    destination.fail_after = None
    assert sync(movies, state, destination, dry_run=False) == 30 - fail_after
    assert destination.watched == movies


def test_checkpoint_survives_restart_and_is_account_scoped(tmp_path):
    first = State(tmp_path, "first")
    first.record(["tt1"], ["tt2"])
    first.close()

    reopened = State(tmp_path, "FIRST")
    assert reopened.pending(["tt1", "tt2"]) == ()
    reopened.close()

    second = State(tmp_path, "second")
    assert second.pending(["tt1", "tt2"]) == ("tt1", "tt2")
    second.close()
