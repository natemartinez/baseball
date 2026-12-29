import { describe, it } from 'node:test';
import assert from 'node:assert';
import { resultBadgeColor } from '../PitchOutcomeFeedWidget.tsx';

describe('pitch outcome result badges', () => {
  it('supports the expanded contact/baserunning outcome taxonomy', () => {
    assert.ok(resultBadgeColor('DOUBLE_PLAY'));
    assert.ok(resultBadgeColor('FIELDERS_CHOICE'));
    assert.ok(resultBadgeColor('ERROR'));
    assert.notStrictEqual(resultBadgeColor('DOUBLE_PLAY'), resultBadgeColor('IN_PLAY_OUT'));
    assert.notStrictEqual(resultBadgeColor('ERROR'), resultBadgeColor('IN_PLAY_OUT'));
  });
});
