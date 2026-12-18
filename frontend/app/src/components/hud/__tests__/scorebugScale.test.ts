import { describe, it } from 'node:test';
import assert from 'node:assert';
import {
  SCOREBUG_DESKTOP_MIN_WIDTH,
  SCOREBUG_DESKTOP_SCALE,
  isDesktopScorebug,
  scorebugScaledSize,
} from '../scorebugScale.ts';

describe('Scorebug desktop scale', () => {
  it('stacks +33% then -15% on desktop web viewports', () => {
    assert.strictEqual(SCOREBUG_DESKTOP_SCALE, 1.1305);
    assert.strictEqual(isDesktopScorebug('web', 1200), true);
    assert.strictEqual(isDesktopScorebug('web', SCOREBUG_DESKTOP_MIN_WIDTH), true);
    assert.strictEqual(isDesktopScorebug('web', 600), false);
    assert.strictEqual(isDesktopScorebug('ios', 1200), false);
    assert.strictEqual(isDesktopScorebug('android', 1200), false);
  });

  it('computes scaled scorebug dimensions', () => {
    assert.deepStrictEqual(scorebugScaledSize(160, 110), { width: 181, height: 124 });
  });
});
