INSERT INTO planning_results
    (job_id, fingerprint, revision, complete, attempts, retry_at, reason, plan, plan_result)
SELECT id, planning_fingerprint, revision, state <> 'observed', planning_attempts,
       retry_at, reason, plan, plan_result
FROM jobs
WHERE id = ? AND (state <> 'observed' OR planning_attempts > 0)
ON CONFLICT (job_id, fingerprint, revision) DO NOTHING;
