import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  computeGloveErrorRadiiPx,
  computePxPerInchY,
  gridToStatcastX,
  gridToStatcastZ,
  resolveSelectorChaseSlot,
  resolveSelectorGridCells,
  statcastToGrid,
  STRIKE_ZONE_CONTENT_BOTTOM,
  STRIKE_ZONE_CONTENT_LEFT,
  STRIKE_ZONE_CONTENT_RIGHT,
  STRIKE_ZONE_CONTENT_TOP,
  STRIKE_ZONE_GRID_CONTENT_SIZE,
  STRIKE_ZONE_GRID_PAD_PX,
} from '../strikeZoneGridMath.ts';
import { getMaxErrorRadiusInches, getExecutedRadiusInches } from '../../../services/gamedayMath.ts';

describe('StrikeZoneGridWidget dynamic scaling and LHB selector mirroring', () => {
  it('computes dynamic pxPerInchY and ryBase/ryExec scaled by batter height', () => {
    const defaultPxY = computePxPerInchY();
    assert.equal(defaultPxY, STRIKE_ZONE_GRID_CONTENT_SIZE / 24);

    // Short batter: 1.45 - 3.00 ft = 1.55 ft = 18.6 in (larger px per inch)
    const shortPxY = computePxPerInchY(1.45, 3.0);
    assert.ok(Math.abs(shortPxY - STRIKE_ZONE_GRID_CONTENT_SIZE / 18.6) < 1e-9);
    assert.ok(shortPxY > defaultPxY);

    // Tall batter: 1.60 - 3.80 ft = 2.20 ft = 26.4 in (smaller px per inch)
    const tallPxY = computePxPerInchY(1.6, 3.8);
    assert.ok(Math.abs(tallPxY - STRIKE_ZONE_GRID_CONTENT_SIZE / 26.4) < 1e-9);
    assert.ok(tallPxY < defaultPxY);

    const defaultRadii = computeGloveErrorRadiiPx(80, 'PERFECT', undefined, 1.5, 3.5);
    const shortRadii = computeGloveErrorRadiiPx(80, 'PERFECT', undefined, 1.45, 3.0);
    const tallRadii = computeGloveErrorRadiiPx(80, 'PERFECT', undefined, 1.6, 3.8);

    const baseIn = getMaxErrorRadiusInches(80);
    const execIn = getExecutedRadiusInches(baseIn, 'PERFECT');

    // Horizontal radius depends only on 17" plate width and stays constant across batter heights
    assert.equal(shortRadii.rxBase, defaultRadii.rxBase);
    assert.equal(tallRadii.rxBase, defaultRadii.rxBase);
    assert.equal(shortRadii.rxExec, defaultRadii.rxExec);

    // Vertical radii scale inversely with batter zone height
    assert.ok(Math.abs(shortRadii.ryBase - baseIn * shortPxY) < 1e-9);
    assert.ok(Math.abs(tallRadii.ryBase - baseIn * tallPxY) < 1e-9);
    assert.ok(shortRadii.ryBase > defaultRadii.ryBase);
    assert.ok(tallRadii.ryBase < defaultRadii.ryBase);

    assert.ok(Math.abs(shortRadii.ryExec - execIn * shortPxY) < 1e-9);
    assert.ok(shortRadii.ryExec > defaultRadii.ryExec);
    assert.ok(tallRadii.ryExec < defaultRadii.ryExec);
  });

  it('falls back safely to [1.50, 3.50] for missing, zero, or invalid zone bounds', () => {
    const expected = computePxPerInchY(1.5, 3.5);
    const invalidPairs: Array<[number | null | undefined, number | null | undefined]> = [
      [undefined, undefined],
      [null, null],
      [0, 0],
      [0, 3.5],
      [1.5, 0],
      [Number.NaN, 3.5],
      [1.5, Number.POSITIVE_INFINITY],
      [3.5, 1.5],
      [2.5, 2.5],
      [0.4, 3.5],
      [1.5, 5.6],
    ];
    for (const [bot, top] of invalidPairs) {
      const pxY = computePxPerInchY(bot, top);
      assert.ok(Number.isFinite(pxY) && pxY > 0);
      assert.equal(pxY, expected);
    }
  });

  it('maps statcastToGrid and gridToStatcastZ against per-batter bounds while keeping X unmirrored', () => {
    // Short batter [1.45, 3.00]
    const shortTop = statcastToGrid(0, 3.0, 1.45, 3.0);
    const shortBot = statcastToGrid(0, 1.45, 1.45, 3.0);
    const shortMid = statcastToGrid(0, 2.225, 1.45, 3.0);

    assert.ok(Math.abs(shortTop.y - STRIKE_ZONE_GRID_PAD_PX) < 1e-9);
    assert.ok(
      Math.abs(shortBot.y - (STRIKE_ZONE_GRID_PAD_PX + STRIKE_ZONE_GRID_CONTENT_SIZE)) < 1e-9,
    );
    assert.ok(
      Math.abs(shortMid.y - (STRIKE_ZONE_GRID_PAD_PX + STRIKE_ZONE_GRID_CONTENT_SIZE / 2)) < 1e-9,
    );

    // Tall batter [1.60, 3.80]
    const tallTop = statcastToGrid(0, 3.8, 1.6, 3.8);
    const tallBot = statcastToGrid(0, 1.6, 1.6, 3.8);
    const tallMid = statcastToGrid(0, 2.7, 1.6, 3.8);

    assert.ok(Math.abs(tallTop.y - STRIKE_ZONE_GRID_PAD_PX) < 1e-9);
    assert.ok(
      Math.abs(tallBot.y - (STRIKE_ZONE_GRID_PAD_PX + STRIKE_ZONE_GRID_CONTENT_SIZE)) < 1e-9,
    );
    assert.ok(
      Math.abs(tallMid.y - (STRIKE_ZONE_GRID_PAD_PX + STRIKE_ZONE_GRID_CONTENT_SIZE / 2)) < 1e-9,
    );

    // Same Statcast z=3.0 sits at the top edge for short batter, inside lower-middle/middle for tall batter
    const z3Short = statcastToGrid(0, 3.0, 1.45, 3.0);
    const z3Tall = statcastToGrid(0, 3.0, 1.6, 3.8);
    assert.ok(z3Tall.y > z3Short.y);

    // Touch-to-Statcast Z maps content edges to (szBot, szTop)
    assert.ok(Math.abs(gridToStatcastZ(STRIKE_ZONE_CONTENT_TOP, 1.45, 3.0) - 3.0) < 1e-9);
    assert.ok(Math.abs(gridToStatcastZ(STRIKE_ZONE_CONTENT_BOTTOM, 1.45, 3.0) - 1.45) < 1e-9);
    assert.ok(Math.abs(gridToStatcastZ(STRIKE_ZONE_CONTENT_TOP, 1.6, 3.8) - 3.8) < 1e-9);
    assert.ok(Math.abs(gridToStatcastZ(STRIKE_ZONE_CONTENT_BOTTOM, 1.6, 3.8) - 1.6) < 1e-9);

    // Chase above/below scales from each batter's zone bounds
    assert.ok(gridToStatcastZ(0, 1.6, 3.8) > 3.8);
    assert.ok(gridToStatcastZ(STRIKE_ZONE_CONTENT_BOTTOM + 20, 1.45, 3.0) < 1.45);

    // X remains unmirrored in catcher world space (+X = catcher's right)
    const leftEdge = statcastToGrid(-0.7083, 2.5, 1.45, 3.0);
    const rightEdge = statcastToGrid(0.7083, 2.5, 1.45, 3.0);
    assert.ok(rightEdge.x > leftEdge.x);
    assert.ok(gridToStatcastX(STRIKE_ZONE_CONTENT_LEFT) < 0);
    assert.ok(gridToStatcastX(STRIKE_ZONE_CONTENT_RIGHT) > 0);
  });

  it('keeps RHB selector layout fixed and mirrors LHB inner cells and ChaseZonePills', () => {
    const rhbGrid = resolveSelectorGridCells('R');
    assert.deepEqual(
      rhbGrid.map((row) => row.map((cell) => cell.id)),
      [
        ['upper-in', 'upper-middle', 'upper-away'],
        ['middle-in', 'heart', 'middle-away'],
        ['lower-in', 'lower-middle', 'lower-away'],
      ],
    );
    assert.equal(rhbGrid[0][0].label, 'Upper-In');
    assert.equal(rhbGrid[0][2].label, 'Upper-Away');

    const lhbGrid = resolveSelectorGridCells('L');
    assert.deepEqual(
      lhbGrid.map((row) => row.map((cell) => cell.id)),
      [
        ['upper-away', 'upper-middle', 'upper-in'],
        ['middle-away', 'heart', 'middle-in'],
        ['lower-away', 'lower-middle', 'lower-in'],
      ],
    );
    // Tapping visual top-right cell for LHB emits batter-relative 'upper-in'
    assert.equal(lhbGrid[0][2].id, 'upper-in');
    assert.equal(lhbGrid[0][2].label, 'Upper-In');
    assert.equal(lhbGrid[0][0].id, 'upper-away');
    assert.equal(lhbGrid[0][0].label, 'Upper-Away');

    // Chase pills: RHB left=chase-in, right=chase-away; LHB left=chase-away, right=chase-in
    assert.deepEqual(resolveSelectorChaseSlot('left', 'R'), {
      zoneId: 'chase-in',
      label: 'CHASE\nIN',
    });
    assert.deepEqual(resolveSelectorChaseSlot('right', 'R'), {
      zoneId: 'chase-away',
      label: 'CHASE\nAWAY',
    });
    assert.deepEqual(resolveSelectorChaseSlot('left', 'L'), {
      zoneId: 'chase-away',
      label: 'CHASE\nAWAY',
    });
    assert.deepEqual(resolveSelectorChaseSlot('right', 'L'), {
      zoneId: 'chase-in',
      label: 'CHASE\nIN',
    });
    assert.deepEqual(resolveSelectorChaseSlot('top', 'L'), {
      zoneId: 'chase-high',
      label: 'CHASE HIGH',
    });
    assert.deepEqual(resolveSelectorChaseSlot('bottom', 'L'), {
      zoneId: 'chase-low',
      label: 'CHASE LOW',
    });
  });

  it('wires zone_xwoba, szBot/szTop, and batterSide through StrikeZoneGridWidget, screen, and modals', () => {
    const gridSource = readFileSync(
      new URL('../StrikeZoneGridWidget.tsx', import.meta.url),
      'utf8',
    );
    const screenSource = readFileSync(
      new URL('../../../screens/BaseballSimScreen.tsx', import.meta.url),
      'utf8',
    );
    const strategySource = readFileSync(
      new URL('../../menus/StrategyMenuModal.tsx', import.meta.url),
      'utf8',
    );
    const drillSource = readFileSync(
      new URL('../../menus/BattingDrillModal.tsx', import.meta.url),
      'utf8',
    );

    assert.doesNotMatch(gridSource, /\bhot_zones\b/);
    assert.doesNotMatch(gridSource, /\bgetZoneSlg\b/);
    assert.match(gridSource, /\bzone_xwoba\b/);
    assert.match(gridSource, /\bgetZoneXwoba\b/);
    assert.match(gridSource, /szBot\?: number/);
    assert.match(gridSource, /szTop\?: number/);
    assert.match(gridSource, /szBot \?\? currentBatter\.sz_bot/);
    assert.match(gridSource, /szTop \?\? currentBatter\.sz_top/);
    assert.match(gridSource, /resolveSelectorGridCells\(/);
    assert.match(gridSource, /resolveSelectorChaseSlot\(/);

    assert.match(screenSource, /currentBatter\?\.sz_bot/);
    assert.match(screenSource, /currentBatter\?\.sz_top/);
    assert.match(screenSource, /<GameField[\s\S]*?szBot=\{batterSzBot\}[\s\S]*?szTop=\{batterSzTop\}/);
    assert.match(screenSource, /<StrikeZoneGridWidget[\s\S]*?szBot=\{batterSzBot\}[\s\S]*?szTop=\{batterSzTop\}/);
    assert.match(strategySource, /currentBatter\?\.sz_bot/);
    assert.match(strategySource, /currentBatter\?\.sz_top/);
    assert.match(strategySource, /<StrikeZoneGridWidget[\s\S]*?batterSide=\{resolvedBatterSide\}[\s\S]*?szBot=\{szBot\}[\s\S]*?szTop=\{szTop\}/);
    assert.match(drillSource, /currentBatter\?\.sz_bot/);
    assert.match(drillSource, /currentBatter\?\.sz_top/);
    assert.match(drillSource, /<StrikeZoneGridWidget[\s\S]*?batterSide=\{batterSide\}[\s\S]*?szBot=\{szBot\}[\s\S]*?szTop=\{szTop\}/);
  });
});
