import React, { useId } from 'react';
import Svg, { ClipPath, Defs, G, Path, Rect } from 'react-native-svg';

import { clampNumber, MIN_STAR_QUARTERS, MAX_STAR_QUARTERS } from '../../services/pitchRatingModel';

const STAR_PATH =
  'M12 2.2l2.86 6.12 6.74.74-5 4.6 1.42 6.64L12 17.02 5.98 20.3 7.4 13.66l-5-4.6 6.74-.74L12 2.2z';

export interface PitchStarRatingProps {
  /** Quarter-star units: 4 = 1.00★, 20 = 5.00★. */
  starQuarters: number;
  size?: number;
  color?: string;
  emptyColor?: string;
  style?: { alignSelf?: 'flex-start' | 'center' | 'flex-end' };
}

export function PitchStarRating({
  starQuarters,
  size = 14,
  color = '#FACC15',
  emptyColor = 'rgba(148, 163, 184, 0.35)',
  style,
}: PitchStarRatingProps) {
  const starBorderColor = '#000000';
  const starBorderWidth = 1.8;
  const rawId = useId();
  const idPrefix = `psr-${rawId.replace(/[^a-zA-Z0-9_-]/g, '')}`;
  const quarters = Math.round(
    clampNumber(starQuarters, MIN_STAR_QUARTERS, MAX_STAR_QUARTERS),
  );
  const stars = quarters / 4;

  return (
    <Svg
      width={size * 5}
      height={size}
      viewBox="0 0 120 24"
      style={style}
      pointerEvents="none"
      accessibilityRole="image"
      accessibilityLabel={`${stars.toFixed(2)} out of 5 stars`}
    >
      <Defs>
        {Array.from({ length: 5 }).map((_, index) => {
          const fillQuarters = Math.max(
            0,
            Math.min(4, quarters - index * 4),
          );
          const fillWidth = (fillQuarters / 4) * 24;
          return (
            <ClipPath id={`${idPrefix}-${index}`} key={index}>
              <Rect x={index * 24} y={0} width={fillWidth} height={24} />
            </ClipPath>
          );
        })}
      </Defs>
      {Array.from({ length: 5 }).map((_, index) => (
        <React.Fragment key={index}>
          <Path
            d={STAR_PATH}
            transform={`translate(${index * 24}, 0)`}
            fill={emptyColor}
            stroke={starBorderColor}
            strokeWidth={starBorderWidth}
            strokeLinejoin="round"
          />
          <G clipPath={`url(#${idPrefix}-${index})`}>
            <Path
              d={STAR_PATH}
              transform={`translate(${index * 24}, 0)`}
              fill={color}
              stroke={starBorderColor}
              strokeWidth={starBorderWidth}
              strokeLinejoin="round"
            />
          </G>
        </React.Fragment>
      ))}
    </Svg>
  );
}
