import { useEffect, useMemo, useRef, useState } from 'react';
import type { MutableRefObject } from 'react';
import * as THREE from 'three';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { useThree } from '@react-three/fiber';

import type { ActiveBattedBallData, ActivePitchData } from './types';
import {
  GameCameraDirector,
  PlateProjector,
  type GameCameraMode,
  type ProjectedPlatePosition,
} from '../camera';
import type {
  BatSpec,
  CpuSwingPlan,
  SwingInputPayload,
} from '../../types/api';
import { useGameStore, type ControlMode, type PitchPhase } from '../../store/gameStore';
import { FIELDING_ZONES } from '../../services/fielders';
import { BattedBallVisualizer } from './BattedBallVisualizer';
import { preloadBaseballModel } from './BaseballMesh';
import { BattingLayer } from './BattingLayer';
import { PlayerActorLayer } from './PlayerActorLayer';
import type { PlayerRigHandle } from './BatterModel';
import type { PlayerActorRole } from './playerActorModel';
import { computePitchCompletionS } from './battingMath';
import { FielderLayer } from './FielderLayer';
import { FoulPoles } from './FoulPoles';
import { PitchReferenceLine } from './PitchReferenceLine';
import { PitchTrailPreview } from './PitchTrailPreview';
import { PitchVisualizer } from './PitchVisualizer';
import {
  breakPowerForFamily,
  type PitchTrailPreviewInput,
} from './pitchTrailProfile';
import {
  INITIAL_TUNNEL_REFERENCE_STATE,
  advanceTunnelReference,
  clearTunnelReference,
  resolveTunnelReferenceColor,
  type TunnelReferenceState,
} from './pitchTunnel';
import type { TeamUniform } from './teamUniforms';
import { Skybox } from './Skybox';
import { WallDistanceMarkers } from './WallDistanceMarkers';
import {
  BATTERS_BOX_LEFT_POS,
  BATTERS_BOX_RIGHT_POS,
  BASE_1B_POS,
  BASE_2B_POS,
  BASE_3B_POS,
  FOUL_LINE_LENGTH,
  FOUL_LINE_LEFT_POS,
  FOUL_LINE_LEFT_ROTATION,
  FOUL_LINE_RIGHT_POS,
  FOUL_LINE_RIGHT_ROTATION,
  HOME_PLATE_CIRCLE_POS,
  HOME_PLATE_CIRCLE_RADIUS,
  MOUND_POS,
  RUBBER_POS,
  battersBoxShape,
  createOutfieldWallCapGeometry,
  createOutfieldWallGeometry,
  dirtSkirtShape,
  homePlateCircleShape,
  homePlateShape,
  infieldGrassShape,
  warningTrackShape,
} from './fieldGeometry';

export const BACKGROUND_COLOR = '#0A0F15';
export const GRASS_COLOR = '#2d6a3f';
export const DIRT_COLOR = '#8e5836';
export const BASE_COLOR = '#f8f9fa';

export const WALL_COLOR = '#12212C';
export const WALL_TRIM_COLOR = '#1F3546';
export const FOUL_POLE_GOLD = '#FFD700';

export const OUTFIELD_TURF_SIZE = 1000;
export const OUTFIELD_TURF_CENTER_Z = -350;

const NOOP = () => { };

export function FieldScene({
  onPlateProjected,
  activePitch,
  onPitchComplete,
  activeBattedBall,
  onBattedBallComplete,
  cameraMode = 'PITCH',
  controlMode = 'PITCHING',
  pitchPhase = 'IDLE',
  battingInputEnabled = false,
  battingChargeRef,
  batSpec,
  batterSide,
  cpuSwingPlan,
  onBattingSwingSubmit,
  pitchPreview,
  tunnelComparisonEnabled = false,
  battingUniform,
  fieldingUniform,
}: {
  onPlateProjected?: (p: ProjectedPlatePosition) => void;
  activePitch?: ActivePitchData | null;
  onPitchComplete?: () => void;
  activeBattedBall?: ActiveBattedBallData | null;
  onBattedBallComplete?: () => void;
  cameraMode?: GameCameraMode;
  controlMode?: ControlMode;
  pitchPhase?: PitchPhase;
  battingInputEnabled?: boolean;
  battingChargeRef?: MutableRefObject<number>;
  batSpec?: BatSpec | null;
  batterSide?: 'L' | 'R';
  cpuSwingPlan?: CpuSwingPlan | null;
  onBattingSwingSubmit?: (swing: SwingInputPayload) => void;
  pitchPreview?: PitchTrailPreviewInput | null;
  tunnelComparisonEnabled?: boolean;
  battingUniform?: TeamUniform;
  fieldingUniform?: TeamUniform;
}) {
  const fallbackChargeRef = useRef(0);
  const chargeRef = battingChargeRef ?? fallbackChargeRef;
  const pitchElapsedRef = useRef(0);
  const isBatting = controlMode === 'BATTING';
  const batterRigRef = useRef<PlayerRigHandle | null>(null);
  const batterRoleRef = useRef<PlayerActorRole>('BATTER');

  const [tunnelState, setTunnelState] = useState<TunnelReferenceState>(
    INITIAL_TUNNEL_REFERENCE_STATE,
  );
  const tunnelStateRef = useRef(tunnelState);

  useEffect(() => {
    pitchElapsedRef.current = 0;
  }, [activePitch?.id]);

  useEffect(() => {
    void preloadBaseballModel();
  }, []);

  useEffect(() => {
    const cleared = clearTunnelReference(tunnelStateRef.current);
    tunnelStateRef.current = cleared;
    setTunnelState(cleared);
  }, [controlMode, tunnelComparisonEnabled]);

  useEffect(() => {
    if (!tunnelComparisonEnabled) return;
    const next = advanceTunnelReference(
      tunnelStateRef.current,
      activePitch ?? null,
    );
    if (next !== tunnelStateRef.current) {
      tunnelStateRef.current = next;
      setTunnelState(next);
    }
  }, [activePitch?.id, tunnelComparisonEnabled]);

  const tunnelReference = useMemo(() => {
    const previous = tunnelState.reference;
    if (!previous) return null;
    return {
      id: previous.id,
      path: {
        release: previous.release,
        plate: previous.plate,
        pfx: previous.pfx,
        flightTime: previous.flightTime,
        breakPower: breakPowerForFamily(previous.trail?.family ?? 'OTHER'),
      },
      color: resolveTunnelReferenceColor(previous),
    };
  }, [tunnelState.reference]);
  const showTunnelReference =
    tunnelComparisonEnabled &&
    cameraMode === 'PITCH' &&
    Boolean(tunnelReference) &&
    Boolean(activePitch || pitchPreview);

  const completionDurationS = useMemo(
    () =>
      activePitch
        ? computePitchCompletionS(activePitch.flightTime, {
            isBatting: isBatting && battingInputEnabled,
            cpuSwingPlan,
            batSpec,
          })
        : undefined,
    [activePitch, isBatting, battingInputEnabled, cpuSwingPlan, batSpec],
  );

  const [outfieldWallGeometry, outfieldWallCapGeometry] = useMemo(() => {
    const wall = createOutfieldWallGeometry();
    const cap = createOutfieldWallCapGeometry();
    return [wall, cap];
  }, []);

  useEffect(() => {
    return () => {
      outfieldWallGeometry.dispose();
      outfieldWallCapGeometry.dispose();
    };
  }, [outfieldWallGeometry, outfieldWallCapGeometry]);

  return (
    <>
      <GameCameraDirector mode={cameraMode} activeBattedBall={activeBattedBall} />
      <color attach="background" args={[BACKGROUND_COLOR]} />
      <Skybox />
      <SceneEnvironment />

      <ambientLight intensity={0.45} />
      <hemisphereLight args={['#cfe2ff', '#2a3324', 0.55]} />
      <directionalLight position={[30, 60, 20]} intensity={1.15} castShadow={false} />
      <directionalLight position={[-45, 35, 25]} intensity={0.35} castShadow={false} />

      {/* Outfield turf */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0, OUTFIELD_TURF_CENTER_Z]}>
        <planeGeometry args={[OUTFIELD_TURF_SIZE, OUTFIELD_TURF_SIZE]} />
        <meshStandardMaterial color={GRASS_COLOR} roughness={0.9} metalness={0.1} />
      </mesh>

      {/* Outfield warning track dirt */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.015, 0]}>
        <shapeGeometry args={[warningTrackShape]} />
        <meshStandardMaterial
          color={DIRT_COLOR}
          roughness={0.95}
          polygonOffset
          polygonOffsetFactor={-1}
          polygonOffsetUnits={-1}
        />
      </mesh>

      {/* Infield dirt skirt */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.020, 0]}>
        <shapeGeometry args={[dirtSkirtShape]} />
        <meshStandardMaterial
          color={DIRT_COLOR}
          roughness={0.95}
          polygonOffset
          polygonOffsetFactor={-1}
          polygonOffsetUnits={-1}
        />
      </mesh>

      {/* Home plate sand circle (holds home plate & batter's boxes) */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={HOME_PLATE_CIRCLE_POS}>
        <circleGeometry args={[HOME_PLATE_CIRCLE_RADIUS, 64]} />
        <meshStandardMaterial
          color={DIRT_COLOR}
          roughness={0.95}
          polygonOffset
          polygonOffsetFactor={-1}
          polygonOffsetUnits={-1}
        />
      </mesh>

      {/* Infield grass diamond (mound cutout & home plate cutout come from the shape) */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.040, 0]}>
        <shapeGeometry args={[infieldGrassShape]} />
        <meshStandardMaterial
          color={GRASS_COLOR}
          roughness={0.9}
          polygonOffset
          polygonOffsetFactor={-2}
          polygonOffsetUnits={-2}
        />
      </mesh>

      {/* Pitcher's mound (33% smaller radius & height) */}
      <mesh position={MOUND_POS}>
        <cylinderGeometry args={[5.7, 6.0, 0.556, 32]} />
        <meshStandardMaterial color={DIRT_COLOR} roughness={0.95} />
      </mesh>

      {/* Pitching rubber */}
      <mesh position={RUBBER_POS}>
        <boxGeometry args={[2.0, 0.1, 0.5]} />
        <meshStandardMaterial color={BASE_COLOR} roughness={0.5} />
      </mesh>

      {/* 1st base */}
      <mesh position={BASE_1B_POS}>
        <boxGeometry args={[1.25, 0.2, 1.25]} />
        <meshStandardMaterial color={BASE_COLOR} roughness={0.5} />
      </mesh>

      {/* 2nd base */}
      <mesh position={BASE_2B_POS}>
        <boxGeometry args={[1.25, 0.2, 1.25]} />
        <meshStandardMaterial color={BASE_COLOR} roughness={0.5} />
      </mesh>

      {/* 3rd base */}
      <mesh position={BASE_3B_POS}>
        <boxGeometry args={[1.25, 0.2, 1.25]} />
        <meshStandardMaterial color={BASE_COLOR} roughness={0.5} />
      </mesh>

      {/* Home plate */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.070, 0]}>
        <shapeGeometry args={[homePlateShape]} />
        <meshStandardMaterial
          color={BASE_COLOR}
          roughness={0.5}
          polygonOffset
          polygonOffsetFactor={-4}
          polygonOffsetUnits={-4}
        />
      </mesh>

      {/* Left Batter's Box */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={BATTERS_BOX_LEFT_POS}>
        <shapeGeometry args={[battersBoxShape]} />
        <meshStandardMaterial
          color="#f8f9fa"
          roughness={0.5}
          polygonOffset
          polygonOffsetFactor={-3}
          polygonOffsetUnits={-3}
        />
      </mesh>

      {/* Right Batter's Box */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={BATTERS_BOX_RIGHT_POS}>
        <shapeGeometry args={[battersBoxShape]} />
        <meshStandardMaterial
          color="#f8f9fa"
          roughness={0.5}
          polygonOffset
          polygonOffsetFactor={-3}
          polygonOffsetUnits={-3}
        />
      </mesh>

      {/* Left-field foul line */}
      <mesh position={FOUL_LINE_LEFT_POS} rotation={FOUL_LINE_LEFT_ROTATION}>
        <boxGeometry args={[0.35, 0.01, FOUL_LINE_LENGTH]} />
        <meshStandardMaterial
          color={BASE_COLOR}
          roughness={0.5}
          polygonOffset
          polygonOffsetFactor={-3}
          polygonOffsetUnits={-3}
        />
      </mesh>

      {/* Right-field foul line */}
      <mesh position={FOUL_LINE_RIGHT_POS} rotation={FOUL_LINE_RIGHT_ROTATION}>
        <boxGeometry args={[0.35, 0.01, FOUL_LINE_LENGTH]} />
        <meshStandardMaterial
          color={BASE_COLOR}
          roughness={0.5}
          polygonOffset
          polygonOffsetFactor={-3}
          polygonOffsetUnits={-3}
        />
      </mesh>

      {/* Outfield home run fence wall */}
      <mesh geometry={outfieldWallGeometry}>
        <meshStandardMaterial color={WALL_COLOR} roughness={0.8} metalness={0.1} />
      </mesh>
      <mesh geometry={outfieldWallCapGeometry}>
        <meshStandardMaterial color={FOUL_POLE_GOLD} roughness={0.4} metalness={0.3} />
      </mesh>

      {/* Outfield distance markers (350, 385, 420) mounted on wall face */}
      <WallDistanceMarkers />

      {/* Outfield foul poles with fair-territory screen wings */}
      <FoulPoles />

      <FielderLayer
        activeBattedBall={activeBattedBall}
        cameraMode={cameraMode}
        uniform={fieldingUniform}
      />

      <DebugZonesOverlay />

      <PlayerActorLayer
        batterRigRef={batterRigRef}
        batterRoleRef={batterRoleRef}
        battingUniform={battingUniform}
        fieldingUniform={fieldingUniform}
      />

      <BattingLayer
        activePitch={activePitch ?? null}
        pitchPhase={pitchPhase}
        inputEnabled={cameraMode === 'PITCH' && isBatting && battingInputEnabled}
        chargeRef={chargeRef}
        pitchElapsedRef={pitchElapsedRef}
        batSpec={batSpec}
        batterSide={batterSide}
        cpuSwingPlan={cpuSwingPlan}
        onSwingSubmit={onBattingSwingSubmit}
        showBat={cameraMode === 'PITCH'}
        uniform={battingUniform}
        batterRigRef={batterRigRef}
        batterRoleRef={batterRoleRef}
      />

      {tunnelReference && showTunnelReference && (
        <PitchReferenceLine
          path={tunnelReference.path}
          color={tunnelReference.color}
          opacity={0.25}
          sampleCount={32}
          dashed={false}
        />
      )}

      {pitchPreview &&
        cameraMode === 'PITCH' &&
        controlMode === 'PITCHING' &&
        pitchPhase === 'IDLE' &&
        !activePitch && <PitchTrailPreview preview={pitchPreview} />}

      {activePitch && (
        <PitchVisualizer
          key={activePitch.id}
          pitchId={activePitch.id}
          release={activePitch.release}
          plate={activePitch.plate}
          pfx={activePitch.pfx}
          flightTime={activePitch.flightTime}
          animation={activePitch.animation}
          trail={activePitch.trail}
          completionDurationS={completionDurationS}
          pitchElapsedRef={pitchElapsedRef}
          onComplete={onPitchComplete ?? NOOP}
        />
      )}

      {activeBattedBall && (
        <BattedBallVisualizer
          key={activeBattedBall.id}
          data={activeBattedBall}
          onComplete={onBattedBallComplete ?? NOOP}
        />
      )}

      {cameraMode === 'PITCH' && (
        <PlateProjector onProject={onPlateProjected} />
      )}
    </>
  );
}

function SceneEnvironment() {
  const gl = useThree((state) => state.gl);
  const scene = useThree((state) => state.scene);

  useEffect(() => {
    const pmrem = new THREE.PMREMGenerator(gl);
    const roomScene = new RoomEnvironment();
    const renderTarget = pmrem.fromScene(roomScene, 0.04);
    scene.environment = renderTarget.texture;
    scene.environmentIntensity = 0.45;

    return () => {
      scene.environment = null;
      renderTarget.dispose();
      roomScene.dispose();
      pmrem.dispose();
    };
  }, [gl, scene]);

  return null;
}

function DebugZonesOverlay() {
  const showDebugZones = useGameStore((s) => s.showDebugZones);
  if (!showDebugZones) return null;

  return (
    <group>
      {FIELDING_ZONES.map((z) => {
        const x0 = z.xMin ?? -240;
        const x1 = z.xMax ?? 240;
        const y0 = z.yMin ?? -30;
        const y1 = z.yMax ?? 420;
        const width = Math.max(1, x1 - x0);
        const depth = Math.max(1, y1 - y0);
        const cx = (x0 + x1) * 0.5;
        const cy = (y0 + y1) * 0.5;
        return (
          <mesh
            key={`zone-3d-${z.id}`}
            position={[cx, 0.08, -cy]}
            rotation={[-Math.PI / 2, 0, 0]}
          >
            <planeGeometry args={[width, depth]} />
            <meshBasicMaterial
              color={z.color}
              transparent
              opacity={0.16}
              depthWrite={false}
            />
          </mesh>
        );
      })}
    </group>
  );
}
