const SESSION_STORAGE_KEY = 'baseball_sim_session_id';
const VALID_SESSION_ID_RE = /^[A-Za-z0-9_-]{1,64}$/;

let inMemorySessionId: string | null = null;

export interface SessionStorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export function generateSessionId(): string {
  const cryptoObj = globalThis.crypto;
  if (cryptoObj && typeof cryptoObj.randomUUID === 'function') {
    const uuid = cryptoObj.randomUUID();
    if (VALID_SESSION_ID_RE.test(uuid)) {
      return uuid;
    }
  }
  const timePart = Date.now().toString(36);
  const randPart = Math.random().toString(36).slice(2, 10);
  const randPart2 = Math.random().toString(36).slice(2, 8);
  return `sess-${timePart}-${randPart}${randPart2}`.slice(0, 64);
}

function resolveWebSessionStorage(): SessionStorageLike | null {
  try {
    if (typeof window !== 'undefined' && window.sessionStorage) {
      return window.sessionStorage;
    }
  } catch {
    // Storage access can throw in restricted browser contexts.
  }
  return null;
}

/**
 * Returns a stable X-Session-Id for this tab (web sessionStorage) or app launch (native memory).
 */
export function getClientSessionId(storageOverride?: SessionStorageLike | null): string {
  const storage = storageOverride !== undefined ? storageOverride : resolveWebSessionStorage();
  if (storage) {
    try {
      const existing = storage.getItem(SESSION_STORAGE_KEY);
      if (existing && VALID_SESSION_ID_RE.test(existing)) {
        inMemorySessionId = existing;
        return existing;
      }
      const created = generateSessionId();
      storage.setItem(SESSION_STORAGE_KEY, created);
      inMemorySessionId = created;
      return created;
    } catch {
      // Fall through to in-memory cache if sessionStorage throws on write.
    }
  }

  if (!inMemorySessionId || !VALID_SESSION_ID_RE.test(inMemorySessionId)) {
    inMemorySessionId = generateSessionId();
  }
  return inMemorySessionId;
}

export function resetClientSessionIdForTest(): void {
  inMemorySessionId = null;
}
