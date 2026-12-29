import React, { useEffect, useMemo, useState } from 'react';
import type * as THREE from 'three';

import { resolveBaseballBatFit } from './baseballBatModel';
import { BAT_LENGTH_FT } from './battingMath';

let batScenePromise: Promise<THREE.Group> | null = null;

function loadBaseballBatScene(): Promise<THREE.Group> {
  if (!batScenePromise) {
    batScenePromise = Promise.all([
      import('./baseballBatAsset'),
      import('three/examples/jsm/loaders/GLTFLoader.js'),
    ])
      .then(([assetModule, loaderModule]) => {
        const assetAny = assetModule as typeof assetModule & {
          default?: {
            resolveBaseballBatUri?: typeof assetModule.resolveBaseballBatUri;
          };
        };
        const loaderAny = loaderModule as typeof loaderModule & {
          default?: { GLTFLoader?: typeof loaderModule.GLTFLoader };
        };
        const resolveUri =
          assetAny.resolveBaseballBatUri ??
          assetAny.default?.resolveBaseballBatUri;
        const Loader = loaderAny.GLTFLoader ?? loaderAny.default?.GLTFLoader;
        if (!resolveUri || !Loader) {
          throw new Error('Baseball bat loader modules did not expose expected exports');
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
        batScenePromise = null;
        console.warn('[BaseballBat] failed to load baseball-bat.glb', error);
        throw error;
      });
  }
  return batScenePromise;
}

export interface BaseballBatProps {
  /** Active bat length in scene feet; defaults to the shared bat spec length. */
  lengthFt?: number;
  fallback?: React.ReactNode;
}

/**
 * Renders frontend/app/assets/baseball-bat.glb with its knob anchored at the
 * bat group origin and its barrel along +Y. Falls back to the procedural bat
 * segments while loading or if the GLB cannot be loaded on the current platform.
 */
export function BaseballBat({
  lengthFt = BAT_LENGTH_FT,
  fallback = null,
}: BaseballBatProps) {
  const [model, setModel] = useState<THREE.Group | null>(null);
  const fit = useMemo(() => resolveBaseballBatFit(lengthFt), [lengthFt]);

  useEffect(() => {
    let cancelled = false;
    loadBaseballBatScene()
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
        // Keep the procedural fallback bat on load failure.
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
      position={[0, fit.offsetY, 0]}
      scale={fit.scale}
    />
  );
}
