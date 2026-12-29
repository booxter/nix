-- A receipt used to be a single movie or an ordered array of tracks.
-- The earliest movie records used the same snake_case keys as tracks.
UPDATE attempts
SET import_receipt = json_object('files', json((
    SELECT json_group_array(json_object(
        'historyId', coalesce(value ->> 'history_id', value ->> 'HistoryID'),
        'downloadId', coalesce(value ->> 'download_id', value ->> 'DownloadID'),
        'droppedPath', coalesce(value ->> 'dropped_path', value ->> 'DroppedPath'),
        'importedPath', coalesce(value ->> 'imported_path', value ->> 'ImportedPath'),
        'occurredAt', coalesce(value ->> 'occurred_at', value ->> 'OccurredAt'),
        'movieId', coalesce(value ->> 'movie_id', value ->> 'MovieID'),
        'movieFileId', coalesce(value ->> 'movie_file_id', value ->> 'MovieFileID'),
        'artistId', value ->> 'artist_id',
        'albumId', value ->> 'album_id',
        'trackId', value ->> 'track_id'
    ) ORDER BY key)
    FROM json_each(CASE json_type(import_receipt)
        WHEN 'array' THEN import_receipt
        ELSE json_array(json(import_receipt))
    END)
)))
WHERE json_type(import_receipt) = 'array'
   OR json_type(import_receipt, '$.MovieID') = 'integer'
   OR json_type(import_receipt, '$.movie_id') = 'integer';

UPDATE jobs SET collection_outcome = CASE
    WHEN instr(collection_error, 'incomplete_download') THEN 'incomplete_download'
    WHEN instr(collection_error, 'not eligible for repair') THEN 'queue_not_ready'
    WHEN instr(collection_error, 'invalid_cue_sheet') THEN 'invalid_cue_sheet'
    ELSE 'other'
END
WHERE collection_error <> '' AND coalesce(collection_outcome, '') = '';

UPDATE jobs SET outcome = 'planner_failed'
WHERE coalesce(outcome, '') = ''
  AND json_extract(plan, '$.explanation') = 'The planner could not produce a valid decision within its attempt limit.';

UPDATE jobs SET reason = json_extract(plan, '$.explanation')
WHERE json_extract(plan, '$.action') = 'no_repair'
  AND reason = json_extract(plan, '$.reason')
  AND json_extract(plan, '$.explanation') <> '';

-- Successful planning used to leave the previous retry deadline behind.
UPDATE jobs SET retry_at = NULL
WHERE state = 'ready' AND reason = '' AND coalesce(pending_action, '') = '';
