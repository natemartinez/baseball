import React, { useEffect, useMemo, useState } from 'react';
import type * as THREE from 'three';

import { resolveBaseballFit } from './baseballModel';

let ballScenePromise: Promise<THREE.Group> | null = null;

function loadBaseballScene(): Promise<THREE.Group> {
  if (!ballScenePromise) {
    ballScenePromise = Promise.all([
      import('./baseballAsset'),
      import('three/examples/jsm/loaders/GLTFLoader.js'),
    ])
      .then(([assetModule, loaderModule]) => {
        const assetAny = assetModule as typeof assetModule & {
          default?: { resolveBaseballUri?: typeof assetModule.resolveBaseballUri };
        };
        const loaderAny = loaderModule as typeof loaderModule & {
          default?: { GLTFLoader?: typeof loaderModule.GLTFLoader };
        };
        const resolveUri =
          assetAny.resolveBaseballUri ?? assetAny.default?.resolveBaseballUri;
        const Loader = loaderAny.GLTFLoader ?? loaderAny.default?.GLTFLoader;
        if (!resolveUri || !Loader) {
          throw new Error('Baseball loader modules did not expose expected exports');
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
        ballScenePromise = null;
        console.warn('[BaseballMesh] failed to load baseball-runtime.glb', error);
        throw error;
      });
  }
  return ballScenePromise;
}

export function preloadBaseballModel(): Promise<THREE.Group | null> {
  return loadBaseballScene().catch(() => null);
}

export interface BaseballMeshProps {
  /** Target outer radius in scene feet. */
  radius?: number;
  fallback?: React.ReactNode;
}

/**
 * Renders the shared optimized baseball GLB at a requested scene radius.
 * The template is loaded once; instances share geometry/materials/textures.
 */
export function BaseballMesh({
  radius = 0.12,
  fallback = null,
}: BaseballMeshProps) {
  const [model, setModel] = useState<THREE.Group | null>(null);
  const fit = useMemo(() => resolveBaseballFit(radius), [radius]);

  useEffect(() => {
    let cancelled = false;
    loadBaseballScene()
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
        // Keep the provided primitive sphere fallback if loading fails.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (!model) {
    return <>{fallback}</>;
  }

  return <primitive object={model} position={fit.offset} scale={fit.scale} />;
}
