import React from 'react';
import {
  Image,
  StyleSheet,
  View,
  type StyleProp,
  type ViewStyle,
} from 'react-native';

import type { PitchAnimation } from '../../types/api';
import {
  BASEBALL_SPIN_ATLAS,
  resolveSpinAxisRow,
} from './baseballSpinAtlas';
import { useBaseballSpinFrame } from './useBaseballSpinFrame';

const BASEBALL_SPIN_ATLAS_IMAGE = require('../../../assets/baseball-spin-atlas.png');

export interface BaseballSpinIconProps {
  animation?: PitchAnimation | null;
  size?: number;
  style?: StyleProp<ViewStyle>;
  fallback?: React.ReactNode;
}

export function BaseballSpinIcon({
  animation,
  size = 20,
  style,
  fallback = null,
}: BaseballSpinIconProps) {
  const row = resolveSpinAxisRow(animation);
  const column = useBaseballSpinFrame(animation);

  if (!animation && fallback) {
    return <>{fallback}</>;
  }

  return (
    <View
      style={[styles.clip, { width: size, height: size, borderRadius: size / 2 }, style]}
      pointerEvents="none"
      accessible={false}
    >
      <Image
        source={BASEBALL_SPIN_ATLAS_IMAGE}
        resizeMode="stretch"
        style={{
          position: 'absolute',
          left: 0,
          top: 0,
          width: size * BASEBALL_SPIN_ATLAS.columns,
          height: size * BASEBALL_SPIN_ATLAS.rows,
          transform: [
            { translateX: -column * size },
            { translateY: -row * size },
          ],
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  clip: {
    overflow: 'hidden',
    flexShrink: 0,
  },
});
