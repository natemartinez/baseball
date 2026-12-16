import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  generateSessionId,
  getClientSessionId,
  resetClientSessionIdForTest,
  type SessionStorageLike,
} from '../sessionId.ts';
import { HttpGameService } from '../HttpGameService.ts';

describe('client session ID & X-Session-Id header', () => {
  it('generates valid session IDs matching backend charset', () => {
    const id = generateSessionId();
    assert.match(id, /^[A-Za-z0-9_-]{1,64}$/);
  });

  it('persists per-tab ID in sessionStorage and reuses in-memory ID when storage is absent', () => {
    resetClientSessionIdForTest();
    const backing = new Map<string, string>();
    const storage: SessionStorageLike = {
      getItem: (k) => backing.get(k) ?? null,
      setItem: (k, v) => {
        backing.set(k, v);
      },
    };

    const first = getClientSessionId(storage);
    const second = getClientSessionId(storage);
    assert.equal(first, second);
    assert.equal(backing.size, 1);

    // Native / no-storage path reuses in-memory per launch
    resetClientSessionIdForTest();
    const mem1 = getClientSessionId(null);
    const mem2 = getClientSessionId(null);
    assert.equal(mem1, mem2);
    assert.notEqual(mem1, first);
  });

  it('attaches X-Session-Id on HttpGameService GET and POST requests', async () => {
    resetClientSessionIdForTest();
    const seenHeaders: Array<string | null> = [];
    const origFetch = globalThis.fetch;
    globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      seenHeaders.push(headers.get('X-Session-Id'));
      return new Response(
        JSON.stringify({
          status: 'ok',
          teams: [],
          count: 0,
          balls: 0,
          strikes: 0,
          outs: 0,
          bases: { first: null, second: null, third: null },
          strategy_intent: {},
        }),
        {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        },
      );
    }) as typeof fetch;

    try {
      const service = new HttpGameService('http://localhost:5050');
      await service.getTeams();
      await service.startGame(1, 2);
      assert.equal(seenHeaders.length, 2);
      assert.ok(seenHeaders[0]);
      assert.equal(seenHeaders[0], seenHeaders[1]);
      assert.match(seenHeaders[0]!, /^[A-Za-z0-9_-]{1,64}$/);
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});
