/** Small bounded LRU/TTL cache used for static client data and cached play bundles. */

export class LRUCache<K, V> {
  private readonly entries = new Map<K, { value: V; expiresAt: number }>();

  constructor(
    private readonly maxEntries: number = 128,
    private readonly ttlMs: number = 0,
    private readonly now: () => number = () => Date.now(),
  ) {}

  private isExpired(entry: { expiresAt: number }): boolean {
    return this.ttlMs > 0 && entry.expiresAt <= this.now();
  }

  get(key: K): V | undefined {
    const entry = this.entries.get(key);
    if (!entry) return undefined;
    if (this.isExpired(entry)) {
      this.entries.delete(key);
      return undefined;
    }
    this.entries.delete(key);
    this.entries.set(key, entry);
    return entry.value;
  }

  set(key: K, value: V): void {
    if (this.entries.has(key)) {
      this.entries.delete(key);
    }
    const expiresAt = this.ttlMs > 0 ? this.now() + this.ttlMs : Number.POSITIVE_INFINITY;
    this.entries.set(key, { value, expiresAt });
    while (this.entries.size > Math.max(1, this.maxEntries)) {
      const oldest = this.entries.keys().next().value as K | undefined;
      if (oldest === undefined) break;
      this.entries.delete(oldest);
    }
  }

  has(key: K): boolean {
    return this.get(key) !== undefined;
  }

  clear(): void {
    this.entries.clear();
  }

  get size(): number {
    for (const [key, entry] of this.entries) {
      if (this.isExpired(entry)) this.entries.delete(key);
    }
    return this.entries.size;
  }
}

export const STATIC_CACHE_MAX_ENTRIES = 32;
export const STATIC_CACHE_TTL_MS = 5 * 60_000;
export const PLAY_BUNDLE_CACHE_MAX_ENTRIES = 64;
export const PLAY_BUNDLE_CACHE_TTL_MS = 120_000;

/** Client-side cache for immutable play/animation bundles keyed by play_id/action_id. */
export const playBundleCache = new LRUCache<string, unknown>(
  PLAY_BUNDLE_CACHE_MAX_ENTRIES,
  PLAY_BUNDLE_CACHE_TTL_MS,
);

export function playCacheKey(
  rulesVersion: string | undefined,
  playId: string,
): string {
  return `${rulesVersion ?? 'rules-unknown'}:${playId}`;
}
