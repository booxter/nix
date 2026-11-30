# ruff: noqa: F821
# The test driver supplies machine and subtest; Nix prepends helpers.py.
from pathlib import PurePosixPath

with subtest("an operator can reopen a movie after restart and choose the file to import"):
    machine.start()
    machine.wait_for_open_port(7878)
    machine.wait_until_succeeds("test -S /run/repairr-planner/planner.sock")
    machine.succeed(f"touch {FIXTURE}/runtime-mismatch", "systemctl start repairr.service")

    job = find_job(machine, "radarr", "Example Movie", view="inbox")
    question = read_job(machine, job)["question"]
    assert question["kind"] == "file", question
    assert submitted_imports(machine) == []

    machine.succeed("systemctl restart repairr.service")
    reopened = wait_for_json(machine, job, ".question != null")
    assert reopened["question"] == question
    assert_planner_stop(
        reopened, "ambiguous_file_selection", "Both videos can be imported. Choose the movie file."
    )
    assert submitted_imports(machine) == []
    answer = choice_request(machine, job, ["movie.mkv", "theatrical.mkv"], "theatrical.mkv")
    assert machine.succeed(answer) == "204"

with subtest("a runtime override after restart imports the file the operator chose"):
    reviewed = reopen_execution_question(machine, job, "runtime")
    question = reviewed["question"]
    assert "Movie runtime: 12 minutes" in question["context"], question
    answer = action_request(
        job + "/answer",
        reviewed["csrfToken"],
        reviewed,
        runtimeMinutes=12,
        guidance="Use the shorter theatrical cut.",
    )
    assert machine.succeed(answer) == "204"

    chosen = str(PurePosixPath(VIDEO).with_name("theatrical.mkv"))
    wait_for_json(machine, job, ".attempts[1].commandId == 1")
    (command,) = submitted_imports(machine)
    (selected,) = command["files"]
    assert selected["path"] == chosen, command
    confirm_from_history(machine, job, chosen, attempt_number=2)
    blocked, imported = read_job(machine, job)["attempts"]
    assert blocked["reasonCode"] == "runtime_mismatch" and blocked["question"] == question, blocked
    assert "reasonCode" not in imported, imported
