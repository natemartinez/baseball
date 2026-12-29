import type { ActivePitchData } from './types';

export interface TunnelReferenceState {
  activeId: string | null;
  inFlight: ActivePitchData | null;
  reference: ActivePitchData | null;
}

export const INITIAL_TUNNEL_REFERENCE_STATE: TunnelReferenceState = {
  activeId: null,
  inFlight: null,
  reference: null,
};

/**
 * Promotes the in-flight pitch to the tunnel reference only after `activePitch`
 * clears, so the current pitch is never drawn as its own comparison line.
 */
export function advanceTunnelReference(
  state: TunnelReferenceState,
  activePitch: ActivePitchData | null,
): TunnelReferenceState {
  if (activePitch) {
    if (state.activeId === activePitch.id) return state;
    return {
      ...state,
      activeId: activePitch.id,
      inFlight: activePitch,
    };
  }
  if (state.inFlight) {
    return {
      activeId: null,
      inFlight: null,
      reference: state.inFlight,
    };
  }
  if (state.activeId !== null) {
    return { ...state, activeId: null };
  }
  return state;
}

export function clearTunnelReference(
  state: TunnelReferenceState,
): TunnelReferenceState {
  if (
    state.activeId === null &&
    state.inFlight === null &&
    state.reference === null
  ) {
    return state;
  }
  return { activeId: null, inFlight: null, reference: null };
}

export function resolveTunnelReferenceColor(
  reference: ActivePitchData | null,
): string {
  return reference?.trail?.color ?? '#94A3B8';
}
