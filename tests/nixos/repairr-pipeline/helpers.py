import json
import shlex
from urllib.parse import urlencode

COMPLETED_QUEUE_ID = 101
UNFINISHED_QUEUE_ID = 102
VIDEO = "/var/lib/repairr-pipeline/Example.Movie.2026/movie.mkv"
PAUSE = "/run/pause-radarr-repairs"
FIXTURE = "/run/radarr-fixture"
REPAIRR = "http://127.0.0.1:8790"
COOKIES = "/tmp/repairr-operator.cookies"


def collect_queue(vm):
    output = vm.succeed("repairr --collect-radarr --config /etc/repairr.json")
    reports = [json.loads(line) for line in output.splitlines()]
    ids = sorted(report["queue_id"] for report in reports)
    assert ids == [COMPLETED_QUEUE_ID, UNFINISHED_QUEUE_ID], reports
    return {report["queue_id"]: report for report in reports}


def assert_fixture_video(video):
    assert video["path_components"] == ["movie.mkv"], video
    probe = video["probe"]
    assert probe["status"] == "ok", probe
    widths = [stream["width"] for stream in probe["streams"] if stream["kind"] == "video"]
    assert widths == [64], probe


def wait_for_json(vm, url, condition):
    """Return the first response that meets the jq condition, including after a restart."""
    select = shlex.quote(f"select({condition})")
    return json.loads(
        vm.wait_until_succeeds(
            f"set -o pipefail; curl -fsS {shlex.quote(url)} | jq -ce {select}", timeout=60
        )
    )


def find_job(vm, service, title, **filters):
    query = urlencode({"service": service, "q": title, **filters})
    (job,) = wait_for_json(vm, f"{REPAIRR}/api/jobs?{query}", "length == 1")
    return f"{REPAIRR}/api/jobs/{job['id']}"


def plan_with_repairs_paused(vm, service="radarr", title="Example Movie"):
    vm.wait_for_open_port(7878)
    vm.wait_until_succeeds("test -S /run/repairr-planner/planner.sock")
    vm.succeed(f"touch /run/pause-{service}-repairs", "systemctl start repairr.service")
    # Follow the same job across restarts and after it leaves the queue.
    try:
        return find_job(vm, service, title, state="ready")
    except Exception:
        print(vm.succeed(f"curl -fsS '{REPAIRR}/api/jobs?service={service}'"))
        raise


def check_removal_recovery(vm, service, title, job):
    fixture = f"/run/{service}-fixture"

    def request_while_hidden(blocklist):
        assert find_job(vm, service, title, view="activity") == job
        case = read_job(vm, job)
        vm.succeed(f"touch {fixture}/queue-hidden")
        request = action_request(job + "/remove", case["csrfToken"], case, blocklist=blocklist)
        assert vm.succeed(request) == "204"
        waiting = wait_for_json(vm, job, '.reasonCode == "removal_absent" and .retryAt')
        vm.succeed("systemctl restart repairr.service")
        assert find_job(vm, service, title, view="history") == job
        assert read_job(vm, job)["pendingAction"] == "delete"
        vm.succeed(shlex.join(["date", "-s", waiting["retryAt"]]))

    def restore_row():
        vm.succeed(f"rm {fixture}/queue-hidden", "systemctl restart repairr.service")

    request_while_hidden(False)
    wait_for_json(vm, job, '.state == "removed" and .pendingAction == null')
    restore_row()

    request_while_hidden(True)
    assert find_job(vm, service, title, view="inbox") == job
    warning = read_job(vm, job)
    assert warning["reasonCode"] == "blocklist_unconfirmed" and "retryAt" not in warning, warning
    assert warning["actions"] == {"dismiss": True}, warning
    vm.succeed("systemctl restart repairr.service")
    assert find_job(vm, service, title, view="inbox") == job
    warning = read_job(vm, job)
    dismiss = action_request(job + "/dismiss", warning["csrfToken"], warning)
    assert vm.succeed(dismiss) == "204"
    assert find_job(vm, service, title, view="history", state="failed") == job
    restore_row()

    vm.succeed(f"touch {fixture}/blocked")
    request_while_hidden(True)
    wait_for_json(vm, job, '.state == "removed" and .pendingAction == null')


def read_job(vm, url):
    return json.loads(vm.succeed(f"curl -fsS -c {COOKIES} {shlex.quote(url)}"))


def assert_planner_stop(job, code, explanation):
    assert (job["reasonCode"], job["reason"]) == (code, explanation), job


def action_request(url, token, case, **fields):
    body = {"revision": case["revision"], "fingerprint": case["fingerprint"], **fields}
    return shlex.join(
        [
            "curl",
            "-sS",
            "-o",
            "/dev/null",
            "-w",
            "%{http_code}",
            "-b",
            COOKIES,
            "-H",
            "Sec-Fetch-Site: same-origin",
            "-H",
            "X-CSRF-Token: " + token,
            "--json",
            json.dumps(body),
            url,
        ]
    )


def choice_request(vm, api, options, selected):
    current = read_job(vm, api + "/question")
    choices = {choice["label"]: choice["value"] for choice in current["question"]["choices"]}
    assert set(choices) == set(options), choices
    return action_request(api + "/answer", current["csrfToken"], current, choice=choices[selected])


def submitted_imports(vm):
    return json.loads(vm.succeed("curl -fsS http://127.0.0.1:7878/fixture/imports"))


def restart_after_lost_reply(vm, job, service):
    """Restart Repairr while the media service still has incomplete import history."""
    fixture = f"/run/{service}-fixture"
    history_checked = f"{fixture}/history-checked"

    def check_pending_import():
        vm.wait_until_succeeds(f"test -e {history_checked}", timeout=60)
        detail = read_job(vm, job)
        (attempt,) = detail["attempts"]
        assert detail["state"] == attempt["state"] == "importing", detail
        assert "commandId" not in attempt and "receipt" not in attempt, attempt
        assert len(submitted_imports(vm)) == 1

    vm.succeed(f"touch {fixture}/drop-reply", f"rm /run/pause-{service}-repairs")
    check_pending_import()

    # Keep the media service running so it counts submissions across the restart.
    # Clear the marker while Repairr is stopped so the next check requires a new history read.
    vm.succeed(
        "systemctl stop repairr.service", f"rm {history_checked}", "systemctl start repairr.service"
    )
    check_pending_import()


def retry_after_queue_outage(vm, job, service):
    """Keep a retry through temporary queue absence and a daemon restart."""
    outage = f"/run/{service}-fixture/queue-unavailable"
    hidden = f"/run/{service}-fixture/queue-hidden"
    vm.succeed(f"touch {outage}", f"rm /run/pause-{service}-repairs")
    waiting = wait_for_json(vm, job, '.state == "ready" and .attempts[0].state == "failed"')
    (failed,) = waiting["attempts"]
    assert "503" in failed["reason"] and "commandId" not in failed, failed
    assert submitted_imports(vm) == []

    # The cached observation still contains the row. A successful queue
    # recheck that omits it must postpone authorization just like the 503.
    vm.succeed(
        "systemctl stop scripted-planner.service",
        f"rm {outage}",
        f"touch {hidden}",
        shlex.join(["date", "-s", waiting["retryAt"]]),
    )
    waiting = wait_for_json(vm, job, '.state == "ready" and (.attempts | length) == 2')
    assert waiting["attempts"][-1]["state"] == "failed", waiting
    assert submitted_imports(vm) == []

    # The media service can return a successful queue response that omits
    # the download while its client is unavailable. Preserve the saved retry.
    vm.succeed(
        "systemctl stop repairr.service",
        "systemctl start repairr.service",
    )
    absent_url = f"{REPAIRR}/api/jobs?service={service}&view=history&state=ready"
    (absent,) = wait_for_json(vm, absent_url, "length == 1")
    assert absent["id"] == waiting["id"], absent
    absent = read_job(vm, job)
    assert absent["attempts"] == waiting["attempts"], absent

    # Restart while the row is still hidden and advance beyond its retry
    # deadline. Nothing should run until the item returns to the queue.
    vm.succeed(
        "systemctl stop repairr.service",
        shlex.join(["date", "-s", waiting["retryAt"]]),
        "systemctl start repairr.service",
    )
    (absent,) = wait_for_json(vm, absent_url, "length == 1")
    assert absent["id"] == waiting["id"] and absent["state"] == "ready", absent
    assert read_job(vm, job)["attempts"] == waiting["attempts"]
    assert submitted_imports(vm) == []

    vm.succeed(f"rm {hidden}", "systemctl restart repairr.service")
    attempt_number = len(waiting["attempts"]) + 1
    importing = wait_for_json(
        vm,
        job,
        '.state == "importing" and .attempts[-1].commandId == 1 '
        f"and (.attempts | length) == {attempt_number}",
    )
    assert "retryAt" not in importing, importing
    return attempt_number


def submitted_removals(vm):
    return json.loads(vm.succeed("curl -fsS http://127.0.0.1:7878/fixture/removals"))


def replace_file(vm, path):
    original = vm.succeed(f"stat -c '%i %s %Y' {path}").split()
    vm.succeed(f"cp -p {path} {path}.new && mv -T {path}.new {path}")
    replacement = vm.succeed(f"stat -c '%i %s %Y' {path}").split()
    assert original[0] != replacement[0] and original[1:] == replacement[1:]
    return replacement


def confirmed_files(vm, job_url, attempt_number=1):
    job = wait_for_json(vm, job_url, '.state == "imported"')
    assert len(job["attempts"]) == attempt_number and "question" not in job, job
    attempt = job["attempts"][-1]
    assert attempt["number"] == attempt_number and attempt["state"] == "imported", attempt
    return attempt["receipt"]["files"]


def confirm_from_history(vm, job_url, expected_path=VIDEO, attempt_number=1):
    vm.succeed(f"touch {FIXTURE}/publish-import")
    (movie,) = confirmed_files(vm, job_url, attempt_number)
    assert movie["historyId"] == 51 and movie["movieFileId"] == 8, movie
    assert movie["droppedPath"] == expected_path and movie["movieId"] == 42, movie
    assert movie["downloadId"] == "SABnzbd_nzo_complete", movie
    assert len(submitted_imports(vm)) == 1


def reopen_execution_question(vm, job, kind):
    """Restart with an unanswered attempt and read its question with fresh credentials."""
    stopped = wait_for_json(vm, job, f".question.kind == {json.dumps(kind)}")
    question = stopped["question"]
    assert stopped["attempts"][-1]["question"] == question, stopped
    assert submitted_imports(vm) == []

    vm.succeed("systemctl restart repairr.service")
    vm.wait_for_open_port(8790)
    reopened = read_job(vm, job + "/question")
    assert reopened["question"] == question and reopened["actions"]["answer"], reopened
    return reopened
