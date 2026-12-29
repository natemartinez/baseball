/**
 * Compact state patch helpers mirroring backend/api/play_cache.py.
 * Lists are replaced atomically; `$delete` removes a dict key.
 */

type PatchValue = unknown;

function isDeleteMarker(value: PatchValue): boolean {
  return (
    typeof value === 'object' &&
    value !== null &&
    !Array.isArray(value) &&
    Object.keys(value as Record<string, unknown>).length === 1 &&
    (value as Record<string, unknown>)['$delete'] === true
  );
}

export function applyStatePatch<T>(base: T, patch: PatchValue): T {
  if (isDeleteMarker(patch)) {
    return null as unknown as T;
  }
  if (patch === null || typeof patch !== 'object' || Array.isArray(patch)) {
    return JSON.parse(JSON.stringify(patch)) as T;
  }
  const result: Record<string, unknown> =
    base && typeof base === 'object' && !Array.isArray(base)
      ? { ...(base as Record<string, unknown>) }
      : {};
  for (const [key, value] of Object.entries(patch as Record<string, unknown>)) {
    if (isDeleteMarker(value)) {
      delete result[key];
    } else if (
      value &&
      typeof value === 'object' &&
      !Array.isArray(value) &&
      result[key] &&
      typeof result[key] === 'object' &&
      !Array.isArray(result[key])
    ) {
      result[key] = applyStatePatch(result[key], value);
    } else {
      result[key] = JSON.parse(JSON.stringify(value));
    }
  }
  return result as T;
}
