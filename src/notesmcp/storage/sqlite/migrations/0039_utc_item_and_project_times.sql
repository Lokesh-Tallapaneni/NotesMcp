-- Item and project times in UTC (CACHE-003): they were stored with the caller's offset, and
-- the cache compares and orders them as text. strftime converts any offset (or Z) to UTC and
-- reads a value without one as UTC; the microseconds are kept from the original text so the
-- result matches Python's isoformat(). Values already in UTC are left alone.

UPDATE items SET created_at = strftime('%Y-%m-%dT%H:%M:%S', created_at)
    || CASE WHEN substr(created_at, 20, 1) = '.' THEN substr(created_at, 20, 7) ELSE '' END
    || '+00:00'
WHERE created_at NOT LIKE '%+00:00' AND strftime('%s', created_at) IS NOT NULL;

UPDATE items SET updated_at = strftime('%Y-%m-%dT%H:%M:%S', updated_at)
    || CASE WHEN substr(updated_at, 20, 1) = '.' THEN substr(updated_at, 20, 7) ELSE '' END
    || '+00:00'
WHERE updated_at NOT LIKE '%+00:00' AND strftime('%s', updated_at) IS NOT NULL;

UPDATE items SET done_at = strftime('%Y-%m-%dT%H:%M:%S', done_at)
    || CASE WHEN substr(done_at, 20, 1) = '.' THEN substr(done_at, 20, 7) ELSE '' END
    || '+00:00'
WHERE done_at IS NOT NULL AND done_at NOT LIKE '%+00:00'
  AND strftime('%s', done_at) IS NOT NULL;

UPDATE projects SET created_at = strftime('%Y-%m-%dT%H:%M:%S', created_at)
    || CASE WHEN substr(created_at, 20, 1) = '.' THEN substr(created_at, 20, 7) ELSE '' END
    || '+00:00'
WHERE created_at NOT LIKE '%+00:00' AND strftime('%s', created_at) IS NOT NULL;

UPDATE projects SET updated_at = strftime('%Y-%m-%dT%H:%M:%S', updated_at)
    || CASE WHEN substr(updated_at, 20, 1) = '.' THEN substr(updated_at, 20, 7) ELSE '' END
    || '+00:00'
WHERE updated_at NOT LIKE '%+00:00' AND strftime('%s', updated_at) IS NOT NULL;
