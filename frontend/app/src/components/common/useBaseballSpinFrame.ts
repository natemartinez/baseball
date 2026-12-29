import { useEffect, useState } from 'react';

import type { PitchAnimation } from '../../types/api';
import {
  frameIndexForElapsed,
  resolveSpinAnimationKey,
} from './baseballSpinAtlas';

export interface UseBaseballSpinFrameOptions {
  enabled?: boolean;
  /** When supplied, derive the frame from this elapsed time instead of rAF. */
  elapsedMs?: number;
}

export function useBaseballSpinFrame(
  animation: PitchAnimation | null | undefined,
  options: UseBaseballSpinFrameOptions = {},
): number {
  const { enabled = true, elapsedMs } = options;
  const animationKey = resolveSpinAnimationKey(animation);
  const [liveColumn, setLiveColumn] = useState(0);
  const isFixed = elapsedMs != null;

  useEffect(() => {
    if (isFixed || !enabled) {
      return;
    }
    let rafId: number | null = null;
    const start = performance.now();

    const tick = (now: number) => {
      const next = frameIndexForElapsed(animation, now - start);
      setLiveColumn((previous) => (previous === next ? previous : next));
      rafId = requestAnimationFrame(tick);
    };
    rafId = requestAnimationFrame(tick);

    return () => {
      if (rafId != null) cancelAnimationFrame(rafId);
    };
    // animationKey captures row and visual playback rate.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [animationKey, enabled, isFixed]);

  if (elapsedMs != null) {
    return frameIndexForElapsed(animation, elapsedMs);
  }
  return enabled ? liveColumn : 0;
}
