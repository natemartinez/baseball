import React, { useId } from 'react';
import { ClipPath, Defs, G, Image as SvgImage, Rect } from 'react-native-svg';

import type { PitchAnimation } from '../../types/api';
import {
  BASEBALL_SPIN_ATLAS,
  resolveSpinAxisRow,
} from './baseballSpinAtlas';
import { useBaseballSpinFrame } from './useBaseballSpinFrame';

const BASEBALL_SPIN_ATLAS_IMAGE = require('../../../assets/baseball-spin-atlas.png');

export interface BaseballSpriteSvgProps {
  animation?: PitchAnimation | null;
  cx: number;
  cy: number;
  width: number;
  height: number;
  /** Explicit atlas column; when omitted, spin is driven by animation/elapsedMs. */
  col?: number;
  /** Optional fixed elapsed time for externally animated surfaces. */
  elapsedMs?: number;
}

export function BaseballSpriteSvg({
  animation,
  cx,
  cy,
  width,
  height,
  col,
  elapsedMs,
}: BaseballSpriteSvgProps) {
  const rawId = useId();
  const clipId = `bb-${rawId.replace(/[^a-zA-Z0-9_-]/g, '')}`;
  const row = resolveSpinAxisRow(animation);
  const autoCol = useBaseballSpinFrame(animation, {
    enabled: col === undefined,
    elapsedMs: col === undefined ? elapsedMs : undefined,
  });
  const column = col ?? autoCol;
  const x = cx - width / 2;
  const y = cy - height / 2;
  const atlasWidth = width * BASEBALL_SPIN_ATLAS.columns;
  const atlasHeight = height * BASEBALL_SPIN_ATLAS.rows;

  return (
    <>
      <Defs>
        <ClipPath id={clipId}>
          <Rect x={x} y={y} width={width} height={height} />
        </ClipPath>
      </Defs>
      <G clipPath={`url(#${clipId})`}>
        <SvgImage
          href={BASEBALL_SPIN_ATLAS_IMAGE}
          x={x - column * width}
          y={y - row * height}
          width={atlasWidth}
          height={atlasHeight}
          preserveAspectRatio="none"
        />
      </G>
    </>
  );
}
