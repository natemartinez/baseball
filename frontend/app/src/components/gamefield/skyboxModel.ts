export const SKYBOX_FACE_ORDER = ['rt', 'lf', 'up', 'dn', 'ft', 'bk'] as const;

export type SkyboxFace = (typeof SKYBOX_FACE_ORDER)[number];

export const SKYBOX_FACE_COUNT = 6;

export const SKYBOX_PUBLIC_BASE_PATH = '/skybox';

export const SKYBOX_FACE_URLS: readonly string[] = SKYBOX_FACE_ORDER.map(
  (face) => `${SKYBOX_PUBLIC_BASE_PATH}/${face}.png`,
);

export interface SkyboxProps {
  rotationY?: number;
}
