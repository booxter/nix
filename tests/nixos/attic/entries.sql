-- Both objects predate the cutoff. Only one was accessed recently.
INSERT INTO cache (name, keypair, is_public, store_dir, priority, upstream_cache_key_names, created_at)
VALUES ('test', 'unused', true, '/nix/store', 40, '[]', now() - interval '90 days');

INSERT INTO nar (id, state, nar_hash, nar_size, compression, created_at)
SELECT id, 'V', md5(name), 4, 'none', now() - interval '60 days'
FROM (VALUES (1, 'keep'), (2, 'gone')) AS entries(id, name);

INSERT INTO object (cache_id, nar_id, store_path_hash, store_path, "references", sigs, created_at, last_accessed_at)
SELECT 1, id, repeat(id::text, 32), '/nix/store/' || repeat(id::text, 32) || '-test',
       '[]', '[]', created_at, CASE WHEN id = 1 THEN now() END
FROM nar;

INSERT INTO chunk (state, chunk_hash, chunk_size, file_size, compression, remote_file, remote_file_id, created_at)
SELECT 'V', md5(name), 4, 4, 'none',
       json_build_object('Local', json_build_object('name', name))::text,
       'local:' || name, now() - interval '60 days'
FROM (VALUES ('keep'), ('gone')) AS entries(name);

INSERT INTO chunkref (nar_id, seq, chunk_id)
SELECT nar.id, 0, chunk.id FROM nar JOIN chunk ON chunk.chunk_hash = nar.nar_hash;
