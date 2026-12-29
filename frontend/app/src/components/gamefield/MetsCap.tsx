import React, { useEffect, useMemo, useState } from 'react';
import type * as THREE from 'three';

import {
  DEFAULT_PLAYER_HEAD,
  resolveMetsCapFit,
  type HeadMeasurements,
} from './metsCapModel';

export {
  DEFAULT_PLAYER_HEAD,
  METS_CAP_FIT,
  resolveMetsCapFit,
  type HeadMeasurements,
} from './metsCapModel';

let capScenePromise: Promise<THREE.Group> | null = null;

function loadMetsCapScene(): Promise<THREE.Group> {
  if (!capScenePromise) {
    capScenePromise = Promise.all([
      import('./metsCapAsset'),
      import('three/examples/jsm/loaders/GLTFLoader.js'),
    ])
      .then(([assetModule, loaderModule]) => {
        const assetAny = assetModule as typeof assetModule & {
          default?: { resolveMetsCapUri?: typeof assetModule.resolveMetsCapUri };
        };
        const loaderAny = loaderModule as typeof loaderModule & {
          default?: { GLTFLoader?: typeof loaderModule.GLTFLoader };
        };
        const resolveUri =
          assetAny.resolveMetsCapUri ?? assetAny.default?.resolveMetsCapUri;
        const Loader = loaderAny.GLTFLoader ?? loaderAny.default?.GLTFLoader;
        if (!resolveUri || !Loader) {
          throw new Error('Mets cap loader modules did not expose expected exports');
        }
        return resolveUri().then((uri) => ({ uri, Loader }));
      })
      .then(
        ({ uri, Loader }) =>
          new Promise<THREE.Group>((resolve, reject) => {
            const loader = new Loader();
            loader.load(uri, (gltf) => resolve(gltf.scene), undefined, reject);
          }),
      )
      .catch((error) => {
        capScenePromise = null;
        console.warn('[MetsCap] failed to load mets-cap.glb', error);
        throw error;
      });
  }
  return capScenePromise;
}

export interface MetsCapProps {
  fallback?: React.ReactNode;
  /** Local-space head measurements of the avatar rendering this cap. */
  head?: HeadMeasurements;
}

/**
 * Renders frontend/app/assets/mets-cap.glb on Mets players only.
 * Falls back to the player's existing primitive cap/visor while loading or if
 * the GLB cannot be loaded on the current platform.
 */
export function MetsCap({
  fallback = null,
  head = DEFAULT_PLAYER_HEAD,
}: MetsCapProps) {
  const [model, setModel] = useState<THREE.Group | null>(null);
  const fit = useMemo(
    () => resolveMetsCapFit(head),
    [head.radius, head.position[0], head.position[1], head.position[2]],
  );

  useEffect(() => {
    let cancelled = false;
    loadMetsCapScene()
      .then((scene) => {
        if (cancelled) return;
        const clone = scene.clone(true);
        clone.traverse((object) => {
          if ((object as THREE.Mesh).isMesh) {
            const mesh = object as THREE.Mesh;
            mesh.castShadow = false;
            mesh.receiveShadow = false;
          }
        });
        setModel(clone);
      })
      .catch(() => {
        // Keep the primitive fallback cap on load failure.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (!model) {
    return <>{fallback}</>;
  }

  return (
    <primitive
      object={model}
      position={fit.position}
      scale={[fit.scale, fit.scaleY, fit.scale]}
    />
  );
}
