import React, { useEffect, useMemo, useRef } from 'react';
import {
  View,
  Text,
  TouchableOpacity,
  StyleSheet,
  Platform,
  Animated,
  Easing,
  type GestureResponderEvent,
} from 'react-native';
import Svg, {
  Ellipse,
  Polygon,
  Rect,
  Text as SvgText,
  G,
} from 'react-native-svg';
import type {
  BatterInfo,
  PitchResultType,
  ResolvedPitchDetails,
  ExecutionTelemetry,
  PitcherAbilityTier,
  PitchAnimation,
} from '../../types/api';
import { STRIKE_ZONES } from '../../types/api';
import {
  getZoneNominalTarget,
  getAbilityTier,
  getAbilityTierColor,
  getTimingTierColor,
  resolveZoneBounds,
} from '../../services/gamedayMath';
import { Colors } from '../../theme/colors';
import { BaseballSpriteSvg } from '../common/BaseballSpriteSvg';
import { resolvePitchAnimation } from '../common/pitchAnimationResolver';
import { resolveBatterSide } from '../gamefield/battingMath';
import {
  buildOuterLZonePolygons,
  getZoneXwoba,
  resolveCornerQuadrantHeat,
  resolveInnerZoneHeat,
  resolveZoneHeatColor,
  type BatterHeatSide,
} from './strikeZoneHeatmap';
import {
  STRIKE_ZONE_CHASE_H,
  STRIKE_ZONE_CHASE_V,
  STRIKE_ZONE_CLOUD_PAD_PX,
  STRIKE_ZONE_CLOUD_SIZE,
  STRIKE_ZONE_CONTAINER_PAD,
  STRIKE_ZONE_CONTENT_BOTTOM,
  STRIKE_ZONE_CONTENT_LEFT,
  STRIKE_ZONE_CONTENT_RIGHT,
  STRIKE_ZONE_CONTENT_TOP,
  STRIKE_ZONE_GRID_BOTTOM_OFFSET,
  STRIKE_ZONE_GRID_BOX_GAP,
  STRIKE_ZONE_GRID_BOX_PAD,
  STRIKE_ZONE_GRID_CONTENT_SIZE,
  STRIKE_ZONE_GRID_CONTENT_TOP,
  STRIKE_ZONE_GRID_HEIGHT,
  STRIKE_ZONE_GRID_PAD_PX,
  STRIKE_ZONE_GRID_SIZE,
  STRIKE_ZONE_GRID_WIDTH,
  STRIKE_ZONE_INNER_LEFT,
  STRIKE_ZONE_INNER_TOP,
  STRIKE_ZONE_SIZE,
  STRIKE_ZONE_WIDGET_SIZE,
  STRIKE_ZONE_WIDGET_WIDTH,
  computeGloveErrorRadiiPx,
  computePxPerInchY,
  gridToStatcastX,
  gridToStatcastZ,
  resolveSelectorChaseSlot,
  resolveSelectorChaseZoneId,
  resolveSelectorGridCells,
  statcastToGrid,
} from './strikeZoneGridMath';

export {
  STRIKE_ZONE_WIDGET_SIZE,
  STRIKE_ZONE_GRID_SIZE,
  STRIKE_ZONE_WIDGET_WIDTH,
  STRIKE_ZONE_GRID_BOTTOM_OFFSET,
  STRIKE_ZONE_GRID_CONTENT_SIZE,
  STRIKE_ZONE_GRID_CONTENT_TOP,
  computePxPerInchY,
  computeGloveErrorRadiiPx,
  gridToStatcastX,
  gridToStatcastZ,
  statcastToGrid,
  resolveSelectorGridCells,
  resolveSelectorChaseZoneId,
  resolveSelectorChaseSlot,
};

interface StrikeZoneGridWidgetProps {
  selectedZone: string;
  onSelectZone: (zone: string) => void;
  currentBatter: BatterInfo;
  latestPitch?: ResolvedPitchDetails | null;
  /** All pitches in the current at-bat, oldest first (numbered 1..n). */
  atBatPitches?: ResolvedPitchDetails[];
  /** Exact catcher's glove target (Statcast feet). */
  gloveTarget?: { x: number; z: number } | null;
  /** Pitcher command rating used to size the spray cloud. */
  commandRating?: number;
  /** Place the glove at an exact x/z (enables tap/drag targeting). */
  onSetGloveTarget?: (x: number, z: number) => void;
  /** Show the zone name + xwOBA labels inside each cell (default true). */
  showZoneLabels?: boolean;
  /** Render the surrounding chase elements fully invisible (default false). */
  chaseTransparent?: boolean;
  /** Effective bat side used to orient the batter-relative heatmap (defaults to handedness). */
  batterSide?: 'L' | 'R';
  /** Per-batter strike zone bottom in Statcast feet (defaults to currentBatter.sz_bot / 1.50). */
  szBot?: number;
  /** Per-batter strike zone top in Statcast feet (defaults to currentBatter.sz_top / 3.50). */
  szTop?: number;
  /** Show the latest-pitch summary below the grid (default true). */
  showPitchSummary?: boolean;
  /** Visual scale applied by the parent overlay; corrects web responder coordinates. */
  coordinateScaleX?: number;
  coordinateScaleY?: number;
  /**
   * 'selector' keeps the 3x3 + chase picker used by the Strategy menu.
   * 'field' renders one strike rectangle with exact-coordinate pitch dots.
   */
  variant?: 'field' | 'selector';
  /** Whether the pitch radius overlay is active (activated upon user pitch tap). */
  showPitchRadius?: boolean;
  /** Strategy-recommended target position shown before a pitch is chosen. */
  recommendedTarget?: { x: number; z: number } | null;

  // Milestone 4 R5 Telemetry & Reticle Props:
  executionTelemetry?: ExecutionTelemetry | null;
  pitcherAbilityTier?: PitcherAbilityTier;
  effectiveCommand?: number;
  realizedLocation?: { x: number; z: number } | null;
  /** Animation for the currently selected pitch, used by the ball marker. */
  selectedPitchAnimation?: PitchAnimation | null;
}

interface NumberedPitch {
  pitch: ResolvedPitchDetails;
  number: number;
}

/**
 * Core UI Component 2: Interactive Strike Zone Grid (3×3 + Chase Border)
 * Displays pitch location, target selection, and batter xwOBA heatmap.
 *
 * Ported from StrikeZoneGridWidget.kt.
 */
export function StrikeZoneGridWidget({
  selectedZone,
  onSelectZone,
  currentBatter,
  latestPitch,
  atBatPitches,
  gloveTarget,
  commandRating,
  onSetGloveTarget,
  showZoneLabels = true,
  chaseTransparent = false,
  batterSide,
  szBot,
  szTop,
  showPitchSummary = true,
  coordinateScaleX = 1,
  coordinateScaleY = 1,
  variant = 'selector',
  showPitchRadius = false,
  recommendedTarget,
  executionTelemetry,
  pitcherAbilityTier,
  effectiveCommand,
  realizedLocation,
  selectedPitchAnimation,
}: StrikeZoneGridWidgetProps) {
  const markerAnimation =
    selectedPitchAnimation ??
    resolvePitchAnimation(latestPitch) ??
    resolvePitchAnimation(latestPitch?.gameday_packet?.execution) ??
    null;
  const sourcePitches =
    atBatPitches !== undefined
      ? atBatPitches
      : latestPitch
        ? [latestPitch]
        : [];
  const numberedPitches: NumberedPitch[] = sourcePitches.map((pitch, i) => ({
    pitch,
    number: i + 1,
  }));
  const resolvedHeatSide: BatterHeatSide =
    batterSide ?? resolveBatterSide(currentBatter.handedness);
  const [zoneBot, zoneTop] = resolveZoneBounds(
    szBot ?? currentBatter.sz_bot,
    szTop ?? currentBatter.sz_top,
  );
  const innerZoneHeat = useMemo(
    () => resolveInnerZoneHeat(currentBatter.zone_xwoba, resolvedHeatSide),
    [currentBatter.zone_xwoba, resolvedHeatSide],
  );
  const cornerQuadrantHeat = useMemo(
    () => resolveCornerQuadrantHeat(currentBatter.zone_xwoba, resolvedHeatSide),
    [currentBatter.zone_xwoba, resolvedHeatSide],
  );
  const heatSignature = useMemo(() => {
    const zones = currentBatter.zone_xwoba ?? {};
    const serializedZones = Object.keys(zones)
      .sort()
      .map((key) => `${key}:${zones[key]}`)
      .join('|');
    return `${currentBatter.id}:${resolvedHeatSide}:${serializedZones}`;
  }, [currentBatter.id, currentBatter.zone_xwoba, resolvedHeatSide]);
  const heatFade = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    heatFade.stopAnimation();
    heatFade.setValue(0);
    const animation = Animated.timing(heatFade, {
      toValue: 1,
      duration: 150,
      easing: Easing.out(Easing.quad),
      useNativeDriver: Platform.OS !== 'web',
    });
    animation.start();
    return () => animation.stop();
  }, [heatFade, heatSignature]);

  // The responder lives on a transparent overlay that exactly covers the grid
  // box. This keeps locationX/locationY in the grid's coordinate space instead
  // of the touched child's space, and it maps the chase strips to the full
  // chase band rather than a few pixels just outside the zone.
  function handleGridGlove(e: GestureResponderEvent) {
    if (!onSetGloveTarget) return;
    // react-native-web derives locationX/Y from getBoundingClientRect, which
    // includes the overlay's CSS scale, so undo that scale before mapping.
    // Native responders already report layout coordinates.
    const scaleX = Platform.OS === 'web' && coordinateScaleX > 0 ? coordinateScaleX : 1;
    const scaleY = Platform.OS === 'web' && coordinateScaleY > 0 ? coordinateScaleY : 1;
    const lx = Math.max(0, Math.min(GRID_WIDTH, e.nativeEvent.locationX / scaleX));
    const ly = Math.max(0, Math.min(GRID_HEIGHT, e.nativeEvent.locationY / scaleY));
    onSetGloveTarget(gridToStatcastX(lx), gridToStatcastZ(ly, zoneBot, zoneTop));
  }

  if (variant === 'field') {
    return (
      <View style={styles.container}>
        <View style={styles.fieldBox}>
          <Animated.View
            pointerEvents="none"
            style={[styles.fieldHeatLayer, { opacity: heatFade }]}
          >
            <Svg width={GRID_WIDTH} height={GRID_HEIGHT}>
              {cornerQuadrantHeat.map((quadrant) => (
                <Polygon
                  key={quadrant.id}
                  points={FIELD_OUTER_L_POLYGONS[quadrant.id]}
                  fill={resolveZoneHeatColor(quadrant.xwoba, 'field')}
                  stroke="rgba(15, 23, 42, 0.28)"
                  strokeWidth={1}
                />
              ))}
              {innerZoneHeat.map((row, rowIndex) =>
                row.map((cell, colIndex) => (
                  <Rect
                    key={`field-heat-${rowIndex}-${colIndex}`}
                    x={CONTENT_LEFT + colIndex * FIELD_HEAT_CELL_PX}
                    y={CONTENT_TOP + rowIndex * FIELD_HEAT_CELL_PX}
                    width={FIELD_HEAT_CELL_PX}
                    height={FIELD_HEAT_CELL_PX}
                    fill={resolveZoneHeatColor(cell.xwoba, 'field')}
                    stroke="rgba(15, 23, 42, 0.22)"
                    strokeWidth={1}
                  />
                )),
              )}
            </Svg>
          </Animated.View>

          {/* One visible rectangle: the rulebook strike zone, edge inclusive. */}
          <View
            style={[
              styles.strikeZoneRect,
              {
                borderTopWidth: 2 / Math.max(coordinateScaleY, 0.01),
                borderBottomWidth: 2 / Math.max(coordinateScaleY, 0.01),
                borderLeftWidth: 2 / Math.max(coordinateScaleX, 0.01),
                borderRightWidth: 2 / Math.max(coordinateScaleX, 0.01),
              },
            ]}
          />

          <View style={styles.fieldGloveLayer}>
            <GloveCloudOverlay
              gloveTarget={gloveTarget}
              commandRating={commandRating}
              markerScaleX={coordinateScaleX}
              markerScaleY={coordinateScaleY}
              showPitchRadius={showPitchRadius}
              executionTelemetry={executionTelemetry}
              pitcherAbilityTier={pitcherAbilityTier}
              effectiveCommand={effectiveCommand}
              realizedLocation={realizedLocation}
              animation={markerAnimation}
              zoneBot={zoneBot}
              zoneTop={zoneTop}
            />
          </View>

          <FieldPitchDots
            pitches={numberedPitches}
            scaleX={coordinateScaleX}
            scaleY={coordinateScaleY}
            zoneBot={zoneBot}
            zoneTop={zoneTop}
            batterSide={resolvedHeatSide}
          />

          <RecommendedTargetMarker
            target={recommendedTarget ?? null}
            scaleX={coordinateScaleX}
            scaleY={coordinateScaleY}
            zoneBot={zoneBot}
            zoneTop={zoneTop}
          />

          {onSetGloveTarget && (
            <View
              style={StyleSheet.absoluteFill}
              onStartShouldSetResponder={() => true}
              onMoveShouldSetResponder={() => true}
              onStartShouldSetResponderCapture={() => true}
              onMoveShouldSetResponderCapture={() => true}
              onResponderGrant={handleGridGlove}
              onResponderMove={handleGridGlove}
            />
          )}
        </View>
      </View>
    );
  }

  const topChase = resolveSelectorChaseSlot('top', resolvedHeatSide);
  const leftChase = resolveSelectorChaseSlot('left', resolvedHeatSide);
  const rightChase = resolveSelectorChaseSlot('right', resolvedHeatSide);
  const bottomChase = resolveSelectorChaseSlot('bottom', resolvedHeatSide);

  return (
    <View style={styles.container}>
      {/* Grid Box */}
      <View style={styles.gridOuter}>
      <View style={styles.gridBox}>
        {/* Chase High */}
        <ChaseZonePill
          zoneId={topChase.zoneId}
          label={topChase.label}
          isSelected={selectedZone === topChase.zoneId}
          pitches={numberedPitches}
          onSelect={onSelectZone}
          transparent={chaseTransparent}
          horizontal
          markerScaleX={coordinateScaleX}
          markerScaleY={coordinateScaleY}
        />

        {/* Middle row: horizontal chase slots + 3×3 */}
        <View style={styles.middleRow}>
          <ChaseZonePill
            zoneId={leftChase.zoneId}
            label={leftChase.label}
            isSelected={selectedZone === leftChase.zoneId}
            pitches={numberedPitches}
            onSelect={onSelectZone}
            transparent={chaseTransparent}
            horizontal={false}
            markerScaleX={coordinateScaleX}
            markerScaleY={coordinateScaleY}
          />
          <InnerStrikeZone3x3
            selectedZone={selectedZone}
            onSelectZone={onSelectZone}
            currentBatter={currentBatter}
            batterSide={resolvedHeatSide}
            zoneBot={zoneBot}
            zoneTop={zoneTop}
            pitches={numberedPitches}
            gloveTarget={gloveTarget}
            commandRating={commandRating}
            showZoneLabels={showZoneLabels}
            markerScaleX={coordinateScaleX}
            markerScaleY={coordinateScaleY}
            showPitchRadius={showPitchRadius}
            executionTelemetry={executionTelemetry}
            pitcherAbilityTier={pitcherAbilityTier}
            effectiveCommand={effectiveCommand}
            realizedLocation={realizedLocation}
            animation={markerAnimation}
          />
          <ChaseZonePill
            zoneId={rightChase.zoneId}
            label={rightChase.label}
            isSelected={selectedZone === rightChase.zoneId}
            pitches={numberedPitches}
            onSelect={onSelectZone}
            transparent={chaseTransparent}
            horizontal={false}
            markerScaleX={coordinateScaleX}
            markerScaleY={coordinateScaleY}
          />
        </View>

        {/* Chase Low */}
        <ChaseZonePill
          zoneId={bottomChase.zoneId}
          label={bottomChase.label}
          isSelected={selectedZone === bottomChase.zoneId}
          pitches={numberedPitches}
          onSelect={onSelectZone}
          transparent={chaseTransparent}
          horizontal
          markerScaleX={coordinateScaleX}
          markerScaleY={coordinateScaleY}
        />
      </View>
      <RecommendedTargetMarker
        target={recommendedTarget ?? null}
        scaleX={coordinateScaleX}
        scaleY={coordinateScaleY}
        zoneBot={zoneBot}
        zoneTop={zoneTop}
      />
      {onSetGloveTarget && (
        <View
          style={StyleSheet.absoluteFill}
          onStartShouldSetResponder={() => true}
          onMoveShouldSetResponder={() => true}
          onStartShouldSetResponderCapture={() => true}
          onMoveShouldSetResponderCapture={() => true}
          onResponderGrant={handleGridGlove}
          onResponderMove={handleGridGlove}
        />
      )}
      </View>

      {/* Latest pitch summary */}
      {showPitchSummary && latestPitch && (
        <PitchOutcomeSummaryBadge latestPitch={latestPitch} />
      )}
    </View>
  );
}

// ─── Inner 3×3 Strike Zone ───────────────────────────────────────────────────

/** Semi-transparent panel backing so the 3D field shows through the HUD. */
const GRID_PANEL_BG = 'rgba(13, 19, 26, 0.45)';
const GRID_INNER_BG = 'rgba(27, 36, 48, 0.3)';

// Fixed grid-box layout aliases from strikeZoneGridMath.
const GRID_BOX_PAD = STRIKE_ZONE_GRID_BOX_PAD;
const GRID_BOX_GAP = STRIKE_ZONE_GRID_BOX_GAP;
const CHASE_H = STRIKE_ZONE_CHASE_H;
const CHASE_V = STRIKE_ZONE_CHASE_V;
const INNER_LEFT = STRIKE_ZONE_INNER_LEFT;
const INNER_TOP = STRIKE_ZONE_INNER_TOP;
const GRID_WIDTH = STRIKE_ZONE_GRID_WIDTH;
const GRID_HEIGHT = STRIKE_ZONE_GRID_HEIGHT;
const CONTAINER_PAD = STRIKE_ZONE_CONTAINER_PAD;
const GRID_CONTENT_PX = STRIKE_ZONE_GRID_CONTENT_SIZE;
const CONTENT_LEFT = STRIKE_ZONE_CONTENT_LEFT;
const CONTENT_TOP = STRIKE_ZONE_CONTENT_TOP;
const CONTENT_RIGHT = STRIKE_ZONE_CONTENT_RIGHT;
const CONTENT_BOTTOM = STRIKE_ZONE_CONTENT_BOTTOM;
const CLOUD_PAD_PX = STRIKE_ZONE_CLOUD_PAD_PX;
const CLOUD_SIZE = STRIKE_ZONE_CLOUD_SIZE;

const FIELD_HEAT_CELL_PX = GRID_CONTENT_PX / 3;
const FIELD_OUTER_L_POLYGONS = buildOuterLZonePolygons({
  outerWidth: GRID_WIDTH,
  outerHeight: GRID_HEIGHT,
  innerLeft: CONTENT_LEFT,
  innerTop: CONTENT_TOP,
  innerRight: CONTENT_RIGHT,
  innerBottom: CONTENT_BOTTOM,
});

function InnerStrikeZone3x3({
  selectedZone,
  onSelectZone,
  currentBatter,
  batterSide,
  zoneBot,
  zoneTop,
  pitches,
  gloveTarget,
  commandRating,
  showZoneLabels,
  markerScaleX,
  markerScaleY,
  showPitchRadius,
  executionTelemetry,
  pitcherAbilityTier,
  effectiveCommand,
  realizedLocation,
  animation,
}: {
  selectedZone: string;
  onSelectZone: (z: string) => void;
  currentBatter: BatterInfo;
  batterSide: BatterHeatSide;
  zoneBot: number;
  zoneTop: number;
  pitches: NumberedPitch[];
  gloveTarget?: { x: number; z: number } | null;
  commandRating?: number;
  showZoneLabels: boolean;
  markerScaleX: number;
  markerScaleY: number;
  showPitchRadius?: boolean;
  executionTelemetry?: ExecutionTelemetry | null;
  pitcherAbilityTier?: PitcherAbilityTier;
  effectiveCommand?: number;
  realizedLocation?: { x: number; z: number } | null;
  animation?: PitchAnimation | null;
}) {
  const selectorRows = useMemo(
    () => resolveSelectorGridCells(batterSide),
    [batterSide],
  );

  return (
    <View style={styles.innerGrid}>
      {selectorRows.map((row, rowIndex) => (
        <View key={`row-${rowIndex}`} style={styles.innerRow}>
          {row.map((cell) => (
            <InnerZoneCell
              key={cell.id}
              zoneId={cell.id}
              displayLabel={cell.label}
              selectedZone={selectedZone}
              currentBatter={currentBatter}
              pitches={pitches}
              showZoneLabels={showZoneLabels}
              onSelect={onSelectZone}
              markerScaleX={markerScaleX}
              markerScaleY={markerScaleY}
            />
          ))}
        </View>
      ))}

      {/* Spray cloud + ball marker, drawn over the grid */}
      <GloveCloudOverlay
        gloveTarget={gloveTarget}
        commandRating={commandRating}
        markerScaleX={markerScaleX}
        markerScaleY={markerScaleY}
        showPitchRadius={showPitchRadius}
        executionTelemetry={executionTelemetry}
        pitcherAbilityTier={pitcherAbilityTier}
        effectiveCommand={effectiveCommand}
        realizedLocation={realizedLocation}
        animation={animation}
        zoneBot={zoneBot}
        zoneTop={zoneTop}
      />
    </View>
  );
}

interface GloveCloudOverlayProps {
  gloveTarget?: { x: number; z: number } | null;
  commandRating?: number;
  markerScaleX: number;
  markerScaleY: number;
  showPitchRadius?: boolean;
  executionTelemetry?: ExecutionTelemetry | null;
  pitcherAbilityTier?: PitcherAbilityTier;
  effectiveCommand?: number;
  realizedLocation?: { x: number; z: number } | null;
  animation?: PitchAnimation | null;
  zoneBot?: number;
  zoneTop?: number;
}

function GloveCloudOverlay({
  gloveTarget,
  commandRating,
  markerScaleX,
  markerScaleY,
  showPitchRadius = false,
  executionTelemetry,
  pitcherAbilityTier,
  effectiveCommand,
  realizedLocation,
  animation,
  zoneBot,
  zoneTop,
}: GloveCloudOverlayProps) {
  const markerPx = gloveTarget
    ? statcastToGrid(gloveTarget.x, gloveTarget.z, zoneBot, zoneTop)
    : null;
  if (!markerPx) return null;

  const cx = markerPx.x + CLOUD_PAD_PX;
  const cy = markerPx.y + CLOUD_PAD_PX;

  const markerSx = Math.max(markerScaleX, 0.01);
  const markerSy = Math.max(markerScaleY, 0.01);
  const minScale = Math.min(markerSx, markerSy);

  // Command & Ability Tier
  const effCmd = effectiveCommand ?? commandRating ?? 80;
  const abilityTier = pitcherAbilityTier ?? getAbilityTier(effCmd);
  const tierAccentColor = getAbilityTierColor(abilityTier);

  // Execution Telemetry
  const timingTier =
    executionTelemetry?.timing_tier ?? executionTelemetry?.timingTier;
  const timingLabel =
    executionTelemetry?.timing_label ?? executionTelemetry?.timingLabel;
  const isExecuted = Boolean(timingTier);
  const timingColor = timingTier ? getTimingTierColor(timingTier) : tierAccentColor;

  // Base & executed radii (scaled vertically against per-batter zone height)
  const executedRadiusIn =
    executionTelemetry?.executed_radius_inches ??
    executionTelemetry?.executedRadiusInches;
  const { rxBase, ryBase, rxExec, ryExec } = computeGloveErrorRadiiPx(
    effCmd,
    timingTier,
    executedRadiusIn,
    zoneBot,
    zoneTop,
  );

  // Center Baseball icon
  const centerBallSize = 20;
  const ballWidth = centerBallSize / markerSx;
  const ballHeight = centerBallSize / markerSy;

  // Executed fill color
  let executedFill = 'rgba(255, 255, 255, 0.05)';
  if (timingTier === 'PERFECT') executedFill = 'rgba(0, 229, 255, 0.18)';
  else if (timingTier === 'GOOD') executedFill = 'rgba(16, 185, 129, 0.15)';
  else if (timingTier === 'OKAY') executedFill = 'rgba(245, 158, 11, 0.12)';
  else if (timingTier === 'POOR') executedFill = 'rgba(239, 68, 68, 0.10)';

  return (
    <View style={[styles.cloudOverlay, { overflow: 'visible' }]} pointerEvents="none">
      <Svg width={CLOUD_SIZE} height={CLOUD_SIZE} style={{ overflow: 'visible' }}>
        {/* Layer a: Base Error Circle (GOOD = 1.0x baseline, counter-scaled) */}
        {showPitchRadius && (
          <Ellipse
            cx={cx}
            cy={cy}
            rx={rxBase}
            ry={ryBase}
            stroke="#FFD700"
            strokeWidth={1.5 / minScale}
            fill="rgba(128, 128, 128, 0.25)"
          />
        )}

        {/* Layer d: Snapping / Blooming on release to executed radius */}
        {isExecuted && (
          <Ellipse
            cx={cx}
            cy={cy}
            rx={rxExec}
            ry={ryExec}
            stroke={timingColor}
            strokeWidth={2.0 / minScale}
            strokeDasharray={timingTier === 'POOR' ? '5, 3' : undefined}
            fill={executedFill}
          />
        )}

        {/* Center Baseball Icon */}
        <BaseballSpriteSvg
          animation={animation}
          cx={cx}
          cy={cy}
          width={ballWidth}
          height={ballHeight}
        />

        {/* Layer e: Timing Feedback Badge pop-in ('PERFECT!', 'EARLY • OKAY') mounted below executed circle */}
        {isExecuted && timingLabel && (
          <G
            transform={`translate(${cx}, ${cy + ryExec + 14 / markerSy}) scale(${1 / markerSx}, ${1 / markerSy})`}
          >
            <Rect
              x={-54}
              y={-9}
              width={108}
              height={18}
              rx={4}
              ry={4}
              fill="rgba(15, 23, 42, 0.95)"
              stroke={timingColor}
              strokeWidth={1.5}
            />
            <SvgText
              textAnchor="middle"
              y={3.5}
              fill={timingColor}
              fontSize={10}
              fontWeight="800"
              letterSpacing={0.8}
            >
              {timingLabel}
            </SvgText>
          </G>
        )}
      </Svg>
    </View>
  );
}

/** Resolve the exact realized pitch location, with legacy fallbacks. */
function pitchRealizedLocation(
  pitch: ResolvedPitchDetails,
  zoneBot: number,
  zoneTop: number,
  batterSide: BatterHeatSide,
): { x: number; z: number } {
  const execution = pitch.gameday_packet?.execution;
  if (
    execution &&
    Number.isFinite(execution.realizedX) &&
    Number.isFinite(execution.realizedZ)
  ) {
    return { x: execution.realizedX, z: execution.realizedZ };
  }

  const intent = pitch.gameday_packet?.intent;
  if (intent && Number.isFinite(intent.targetX) && Number.isFinite(intent.targetZ)) {
    return { x: intent.targetX, z: intent.targetZ };
  }

  const nominal = getZoneNominalTarget(
    pitch.actual_zone || 'heart',
    zoneBot,
    zoneTop,
    batterSide,
  );
  return { x: nominal.x, z: nominal.z };
}

function FieldPitchDots({
  pitches,
  scaleX,
  scaleY,
  zoneBot,
  zoneTop,
  batterSide,
}: {
  pitches: NumberedPitch[];
  scaleX: number;
  scaleY: number;
  zoneBot: number;
  zoneTop: number;
  batterSide: BatterHeatSide;
}) {
  if (pitches.length === 0) return null;

  const sx = Math.max(scaleX, 0.01);
  const sy = Math.max(scaleY, 0.01);
  const slotWidth = PITCH_MARKER_SIZE / sx;
  const slotHeight = PITCH_MARKER_SIZE / sy;

  return (
    <View style={styles.fieldDotsOverlay}>
      {pitches.map(({ pitch, number }) => {
        const location = pitchRealizedLocation(pitch, zoneBot, zoneTop, batterSide);
        const px = statcastToGrid(location.x, location.z, zoneBot, zoneTop);
        return (
          <View
            key={`${number}-${pitch.pitch_name}`}
            style={[
              styles.fieldDotSlot,
              {
                left: INNER_LEFT + px.x - slotWidth / 2,
                top: INNER_TOP + px.y - slotHeight / 2,
                width: slotWidth,
                height: slotHeight,
              },
            ]}
          >
            <View
              style={[
                styles.pitchNumberMarker,
                {
                  backgroundColor: pitchMarkerColor(pitch.pitch_result),
                  transform: [{ scaleX: 1 / sx }, { scaleY: 1 / sy }],
                },
              ]}
            >
              <Text style={styles.pitchNumberText}>{number}</Text>
            </View>
          </View>
        );
      })}
    </View>
  );
}

function InnerZoneCell({
  zoneId,
  displayLabel,
  selectedZone,
  currentBatter,
  pitches,
  showZoneLabels,
  onSelect,
  markerScaleX,
  markerScaleY,
}: {
  zoneId: string;
  displayLabel: string;
  selectedZone: string;
  currentBatter: BatterInfo;
  pitches: NumberedPitch[];
  showZoneLabels: boolean;
  onSelect: (z: string) => void;
  markerScaleX: number;
  markerScaleY: number;
}) {
  const isSelected = selectedZone === zoneId;
  const zonePitches = pitches.filter((p) => p.pitch.actual_zone === zoneId);
  const xwoba = getZoneXwoba(currentBatter.zone_xwoba, zoneId);
  const heatBg = resolveZoneHeatColor(xwoba, 'selector');

  const xwobaMillis = Math.round(xwoba * 1000);
  const xwobaLabel =
    xwobaMillis >= 1000
      ? (xwobaMillis / 1000).toFixed(3)
      : '.' + String(Math.max(0, xwobaMillis)).padStart(3, '0');

  return (
    <TouchableOpacity
      onPress={() => onSelect(zoneId)}
      activeOpacity={0.75}
      style={[
        styles.innerCell,
        {
          backgroundColor: heatBg,
          borderColor: isSelected ? '#FFFFFF' : 'rgba(144, 164, 174, 0.27)',
          borderWidth: isSelected ? 2 : 1,
        },
      ]}
    >
      {showZoneLabels && (
        <>
          <Text style={[styles.cellLabel, { fontWeight: zoneId === STRIKE_ZONES.HEART ? '900' : '400' }]}>
            {displayLabel}
          </Text>
          <Text style={[styles.xwobaLabel, { color: xwoba >= 0.4 ? Colors.yellow : Colors.textSecondary }]}>
            {xwobaLabel}
          </Text>
        </>
      )}
      <ZonePitchMarkers
        pitches={zonePitches}
        scaleX={markerScaleX}
        scaleY={markerScaleY}
      />
    </TouchableOpacity>
  );
}

// ─── Chase Zone Pill ──────────────────────────────────────────────────────────

function ChaseZonePill({
  zoneId, label, isSelected, pitches, onSelect, horizontal, transparent = false,
  markerScaleX, markerScaleY,
}: {
  zoneId: string;
  label: string;
  isSelected: boolean;
  pitches: NumberedPitch[];
  onSelect: (z: string) => void;
  horizontal: boolean;
  transparent?: boolean;
  markerScaleX: number;
  markerScaleY: number;
}) {
  const zonePitches = pitches.filter((p) => p.pitch.actual_zone === zoneId);

  if (transparent) {
    return (
      <TouchableOpacity
        onPress={() => onSelect(zoneId)}
        activeOpacity={0.75}
        style={[
          styles.chasePill,
          horizontal ? styles.chasePillH : styles.chasePillV,
          isSelected
            ? {
                backgroundColor: 'rgba(64, 196, 255, 0.18)',
                borderColor: '#FFFFFF',
                borderWidth: 2,
              }
            : {
                backgroundColor: 'transparent',
                borderColor: 'transparent',
                borderWidth: 0,
              },
        ]}
      >
        <ZonePitchMarkers
          pitches={zonePitches}
          scaleX={markerScaleX}
          scaleY={markerScaleY}
        />
      </TouchableOpacity>
    );
  }

  return (
    <TouchableOpacity
      onPress={() => onSelect(zoneId)}
      activeOpacity={0.75}
      style={[
        styles.chasePill,
        horizontal ? styles.chasePillH : styles.chasePillV,
        {
          backgroundColor: isSelected ? 'rgba(2, 136, 209, 0.35)' : 'transparent',
          borderColor: isSelected ? Colors.blue : Colors.borderSecondary,
          borderWidth: isSelected ? 2 : 1,
        },
      ]}
    >
      <Text style={[styles.chaseLabel, { color: isSelected ? Colors.blueSky : Colors.textMuted }]}>
        {label}
      </Text>
      <ZonePitchMarkers
        pitches={zonePitches}
        scaleX={markerScaleX}
        scaleY={markerScaleY}
      />
    </TouchableOpacity>
  );
}

// ─── Strategy Recommended Target Marker ──────────────────────────────────────

const RECOMMENDED_TARGET_SIZE = 20;

function RecommendedTargetMarker({
  target,
  scaleX,
  scaleY,
  zoneBot,
  zoneTop,
}: {
  target: { x: number; z: number } | null;
  scaleX: number;
  scaleY: number;
  zoneBot: number;
  zoneTop: number;
}) {
  const pulse = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    if (!target) {
      pulse.stopAnimation();
      pulse.setValue(0);
      return;
    }
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(pulse, {
          toValue: 1,
          duration: 850,
          easing: Easing.inOut(Easing.sin),
          useNativeDriver: Platform.OS !== 'web',
        }),
        Animated.timing(pulse, {
          toValue: 0,
          duration: 850,
          easing: Easing.inOut(Easing.sin),
          useNativeDriver: Platform.OS !== 'web',
        }),
      ]),
    );
    loop.start();
    return () => {
      loop.stop();
      pulse.stopAnimation();
    };
  }, [target, pulse]);

  if (!target) return null;

  const px = statcastToGrid(target.x, target.z, zoneBot, zoneTop);
  const sx = Math.max(scaleX, 0.01);
  const sy = Math.max(scaleY, 0.01);
  const slotWidth = RECOMMENDED_TARGET_SIZE / sx;
  const slotHeight = RECOMMENDED_TARGET_SIZE / sy;
  const opacity = pulse.interpolate({
    inputRange: [0, 1],
    outputRange: [0.55, 1],
  });
  const scale = pulse.interpolate({
    inputRange: [0, 1],
    outputRange: [0.9, 1.18],
  });

  return (
    <View style={styles.fieldDotsOverlay} pointerEvents="none">
      <View
        style={[
          styles.fieldDotSlot,
          {
            left: INNER_LEFT + px.x - slotWidth / 2,
            top: INNER_TOP + px.y - slotHeight / 2,
            width: slotWidth,
            height: slotHeight,
          },
        ]}
      >
        <Animated.View
          style={[
            styles.recommendedTargetRing,
            {
              opacity,
              transform: [
                { scaleX: 1 / sx },
                { scaleY: 1 / sy },
                { scale },
              ],
            },
          ]}
        >
          <View style={styles.recommendedTargetDot} />
        </Animated.View>
      </View>
    </View>
  );
}

// ─── Pitch Markers ────────────────────────────────────────────────────────────

const PITCH_MARKER_SIZE = 18;

function ZonePitchMarkers({
  pitches,
  scaleX,
  scaleY,
}: {
  pitches: NumberedPitch[];
  scaleX: number;
  scaleY: number;
}) {
  if (pitches.length === 0) return null;

  const sx = Math.max(scaleX, 0.01);
  const sy = Math.max(scaleY, 0.01);

  return (
    <View style={styles.pitchMarkersOverlay}>
      {pitches.map(({ pitch, number }) => (
        <View
          key={`${number}-${pitch.pitch_name}`}
          style={[
            styles.pitchMarkerSlot,
            {
              width: PITCH_MARKER_SIZE / sx,
              height: PITCH_MARKER_SIZE / sy,
            },
          ]}
        >
          <View
            style={[
              styles.pitchNumberMarker,
              {
                backgroundColor: pitchMarkerColor(pitch.pitch_result),
                transform: [{ scaleX: 1 / sx }, { scaleY: 1 / sy }],
              },
            ]}
          >
            <Text style={styles.pitchNumberText}>{number}</Text>
          </View>
        </View>
      ))}
    </View>
  );
}

function PitchOutcomeSummaryBadge({ latestPitch }: { latestPitch: ResolvedPitchDetails }) {
  const color = outcomeSummaryColor(latestPitch.pitch_result);
  return (
    <View style={[styles.summaryBadge, { borderColor: color + '99' }]}>
      <View style={[styles.summaryDot, { backgroundColor: color }]} />
      <Text style={styles.summaryText} numberOfLines={2}>
        {latestPitch.pitch_name} ({latestPitch.velocity_mph} mph, {latestPitch.spin_rpm} RPM) in{' '}
        {latestPitch.actual_zone} → {latestPitch.pitch_result.replace(/_/g, ' ')}
      </Text>
    </View>
  );
}

function pitchMarkerColor(result: PitchResultType): string {
  switch (result) {
    case 'HOME_RUN':
    case 'DOUBLE':
    case 'SINGLE':
    case 'TRIPLE':
      return Colors.red;
    case 'SWINGING_STRIKE':
    case 'CALLED_STRIKE':
      return '#FF9100';
    case 'FOUL':
      return '#FFEA00';
    case 'BALL':
      return Colors.green;
    default:
      return '#2979FF';
  }
}

function outcomeSummaryColor(result: PitchResultType): string {
  switch (result) {
    case 'HOME_RUN': return Colors.red;
    case 'SWINGING_STRIKE': return '#FF9100';
    case 'CALLED_STRIKE': return Colors.amber;
    case 'BALL': return Colors.green;
    case 'FOUL': return '#FFEA00';
    default: return Colors.blue;
  }
}

// ─── Styles ──────────────────────────────────────────────────────────────────

const styles = StyleSheet.create({
  container: {
    backgroundColor: 'transparent',
    padding: CONTAINER_PAD,
    gap: 10,
    alignItems: 'center',
  },
  gridOuter: { position: 'relative' },
  // Field variant: one visible rectangle, with the chase/waste bands kept as
  // invisible tap area and dot-rendering space.
  fieldBox: { position: 'relative', width: GRID_WIDTH, height: GRID_HEIGHT },
  strikeZoneRect: {
    position: 'absolute',
    left: CONTENT_LEFT,
    top: CONTENT_TOP,
    width: GRID_CONTENT_PX,
    height: GRID_CONTENT_PX,
    borderWidth: 2,
    borderColor: 'rgba(236, 240, 245, 0.9)',
    borderRadius: 2,
    backgroundColor: 'rgba(27, 36, 48, 0.14)',
    pointerEvents: 'none',
  },
  fieldHeatLayer: {
    position: 'absolute',
    left: 0,
    top: 0,
    width: GRID_WIDTH,
    height: GRID_HEIGHT,
  },
  fieldGloveLayer: {
    position: 'absolute',
    left: INNER_LEFT,
    top: INNER_TOP,
    width: STRIKE_ZONE_SIZE,
    height: STRIKE_ZONE_SIZE,
    pointerEvents: 'none',
  },
  fieldDotsOverlay: {
    position: 'absolute',
    left: 0,
    top: 0,
    width: GRID_WIDTH,
    height: GRID_HEIGHT,
    pointerEvents: 'none',
  },
  fieldDotSlot: {
    position: 'absolute',
    alignItems: 'center',
    justifyContent: 'center',
  },
  recommendedTargetRing: {
    width: RECOMMENDED_TARGET_SIZE,
    height: RECOMMENDED_TARGET_SIZE,
    borderRadius: RECOMMENDED_TARGET_SIZE / 2,
    borderWidth: 2,
    borderColor: '#10B981',
    backgroundColor: 'rgba(16, 185, 129, 0.18)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  recommendedTargetDot: {
    width: 6,
    height: 6,
    borderRadius: 3,
    backgroundColor: '#10B981',
  },
  // Grid outer box
  gridBox: {
    backgroundColor: GRID_PANEL_BG,
    borderRadius: 8,
    padding: GRID_BOX_PAD,
    gap: GRID_BOX_GAP,
  },
  middleRow: {
    flexDirection: 'row',
    alignItems: 'stretch',
    justifyContent: 'center',
    gap: GRID_BOX_GAP,
    height: STRIKE_ZONE_SIZE,
  },
  // Inner 3×3 — fixed square so the strike zone holds a 1:1 ratio
  innerGrid: {
    position: 'relative',
    width: STRIKE_ZONE_SIZE,
    height: STRIKE_ZONE_SIZE,
    borderRadius: 4,
    backgroundColor: GRID_INNER_BG,
    padding: 2,
    gap: 2,
  },
  cloudOverlay: {
    position: 'absolute',
    left: -CLOUD_PAD_PX,
    top: -CLOUD_PAD_PX,
    width: CLOUD_SIZE,
    height: CLOUD_SIZE,
    pointerEvents: 'none',
    overflow: 'visible',
  },
  innerRow: { flex: 1, flexDirection: 'row', gap: 2 },
  innerCell: { flex: 1, borderRadius: 3, alignItems: 'center', justifyContent: 'center', padding: 2 },
  cellLabel: { fontSize: 9, color: '#FFF', textAlign: 'center' },
  xwobaLabel: { fontSize: 8.5, fontWeight: '700', textAlign: 'center' },
  // Numbered pitch markers
  pitchMarkersOverlay: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    pointerEvents: 'none',
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    justifyContent: 'center',
    alignContent: 'center',
    gap: 2,
    padding: 2,
  },
  pitchMarkerSlot: {
    alignItems: 'center',
    justifyContent: 'center',
  },
  pitchNumberMarker: {
    width: PITCH_MARKER_SIZE,
    height: PITCH_MARKER_SIZE,
    borderRadius: PITCH_MARKER_SIZE / 2,
    borderWidth: 1.5,
    borderColor: '#FFF',
    alignItems: 'center',
    justifyContent: 'center',
    elevation: 4,
  },
  pitchNumberText: {
    color: '#000',
    fontSize: 9,
    fontWeight: '900',
    includeFontPadding: false,
  },
  // Chase pill
  chasePill: { borderRadius: 4, alignItems: 'center', justifyContent: 'center', padding: 4 },
  chasePillH: { height: CHASE_H },
  chasePillV: { width: CHASE_V },
  chaseLabel: { fontSize: 8.5, fontWeight: '700', textAlign: 'center' },
  // Summary badge
  summaryBadge: { flexDirection: 'row', alignItems: 'center', gap: 6, backgroundColor: '#0A0E13', borderRadius: 6, borderWidth: 1, paddingHorizontal: 8, paddingVertical: 4, width: '100%' },
  summaryDot: { width: 8, height: 8, borderRadius: 4 },
  summaryText: { flex: 1, fontSize: 11, fontWeight: '600', color: '#FFF', fontVariant: ['tabular-nums'] },
});
