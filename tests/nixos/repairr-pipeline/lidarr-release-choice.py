# ruff: noqa: F821
# The test driver supplies machine and subtest; Nix prepends helpers.py.
with subtest("the operator's edition selects the release and tracks imported into Lidarr"):
    machine.start()
    machine.wait_for_open_port(7878)
    machine.wait_until_succeeds("test -S /run/repairr-planner/planner.sock")
    machine.succeed("systemctl start repairr.service")
    job = find_job(machine, "lidarr", "Example Artist", view="inbox")
    question = read_job(machine, job)["question"]
    assert question["kind"] == "release", question
    assert submitted_imports(machine) == []

    machine.succeed("systemctl restart repairr.service")
    reopened = wait_for_json(machine, job, ".question != null")
    assert reopened["question"] == question
    assert_planner_stop(
        reopened, "ambiguous_release", "The same songs appear on both editions. Choose a release."
    )
    original = "Example Album — CD (release 81)"
    reissue = "Example Album Reissue — CD (release 82)"
    answer = choice_request(machine, job, [original, reissue], reissue)
    machine.wait_for_open_port(443)
    machine.succeed(shlex.join(["python3", "/etc/choose-release.py", reissue]))
    # A second open tab still has the previous revision of the question.
    assert machine.succeed(answer) == "409"
    machine.succeed("touch /run/lidarr-fixture/publish-second-track")
    files = confirmed_files(machine, job)
    (command,) = submitted_imports(machine)
    assert [(file["albumReleaseId"], file["trackIds"]) for file in command["files"]] == [
        (82, [21]),
        (82, [22]),
    ], command
    assert {file["trackId"] for file in files} == {21, 22}, files
