import { describe, it } from 'node:test';
import assert from 'node:assert';
import {
  PLAY_BUNDLE_CACHE_MAX_ENTRIES,
  LRUCache,
  playBundleCache,
  playCacheKey,
} from '../clientCache.ts';
import { applyStatePatch } from '../statePatch.ts';
import { runIdempotentRequest } from '../idempotentRetry.ts';
import { BaseballApiError } from '../../types/api.ts';

describe('client caches and retry policy', () => {
  it('bounds LRU entries and expires TTL items', () => {
    let now = 0;
    const cache = new LRUCache<string, number>(2, 100, () => now);
    cache.set('a', 1);
    cache.set('b', 2);
    assert.strictEqual(cache.get('a'), 1); // moves a to MRU
    cache.set('c', 3);
    assert.strictEqual(cache.get('b'), undefined);
    assert.strictEqual(cache.get('a'), 1);
    assert.strictEqual(cache.get('c'), 3);
    now = 150;
    assert.strictEqual(cache.get('a'), undefined);
    assert.strictEqual(cache.size, 0);
  });

  it('keys play bundles by rules version and play id with bounded cache', () => {
    assert.notStrictEqual(
      playCacheKey('rules-a', 'play-1'),
      playCacheKey('rules-b', 'play-1'),
    );
    playBundleCache.clear();
    for (let i = 0; i <= PLAY_BUNDLE_CACHE_MAX_ENTRIES; i += 1) {
      playBundleCache.set(`play-${i}`, { i });
    }
    assert.strictEqual(playBundleCache.size, PLAY_BUNDLE_CACHE_MAX_ENTRIES);
    assert.strictEqual(playBundleCache.get('play-0'), undefined);
    playBundleCache.clear();
  });

  it('applies compact state patches without mutating the base state', () => {
    const base = {
      bases: { first: { id: 1 }, second: null },
      balls: 0,
      remove_me: true,
    };
    const patch = {
      bases: { first: null },
      balls: 1,
      remove_me: { $delete: true },
    };
    const updated = applyStatePatch(base, patch);
    assert.deepStrictEqual(updated, {
      bases: { first: null, second: null },
      balls: 1,
    });
    assert.deepStrictEqual(base.bases.first, { id: 1 });
    assert.strictEqual(base.remove_me, true);
  });

  it('retries transient failures but not client errors', async () => {
    let attempts = 0;
    const value = await runIdempotentRequest(async () => {
      attempts += 1;
      if (attempts < 2) throw new TypeError('network dropped');
      return 'ok';
    });
    assert.strictEqual(value, 'ok');
    assert.strictEqual(attempts, 2);

    let nonRetryAttempts = 0;
    await assert.rejects(async () => {
      await runIdempotentRequest(async () => {
        nonRetryAttempts += 1;
        throw new BaseballApiError(
          { status: 'error', error_code: 'BAD_REQUEST', message: 'bad', timestamp: '' },
          400,
        );
      });
    });
    assert.strictEqual(nonRetryAttempts, 1);
  });
});
