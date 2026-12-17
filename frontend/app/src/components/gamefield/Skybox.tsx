import { useEffect } from 'react';
import * as THREE from 'three';
import { useThree } from '@react-three/fiber';

import { SKYBOX_FACE_URLS } from './skyboxModel';
import type { SkyboxProps } from './skyboxModel';

export type { SkyboxProps } from './skyboxModel';

/**
 * Standalone cubemap skybox backed by static files in `frontend/app/public/skybox`.
 * Native resolves `Skybox.native.tsx` and keeps the solid scene background fallback.
 */
export function Skybox({ rotationY = 0 }: SkyboxProps) {
  const scene = useThree((state) => state.scene);

  useEffect(() => {
    let cancelled = false;
    let cubeTexture: THREE.CubeTexture | null = null;
    const loader = new THREE.CubeTextureLoader();
    const previousBackground = scene.background;
    const previousIntensity = scene.backgroundIntensity;
    const previousRotation = scene.backgroundRotation.clone();

    loader.load(
      [...SKYBOX_FACE_URLS],
      (texture) => {
        if (cancelled) {
          texture.dispose();
          return;
        }
        texture.colorSpace = THREE.SRGBColorSpace;
        cubeTexture = texture;
        scene.background = texture;
        scene.backgroundIntensity = 1;
        scene.backgroundRotation.set(0, rotationY, 0);
      },
      undefined,
      () => {
        // Keep the existing solid background color if the skybox fails to load.
      },
    );

    return () => {
      cancelled = true;
      if (cubeTexture && scene.background === cubeTexture) {
        scene.background = previousBackground;
        scene.backgroundIntensity = previousIntensity;
        scene.backgroundRotation.copy(previousRotation);
      }
      cubeTexture?.dispose();
    };
  }, [rotationY, scene]);

  return null;
}
