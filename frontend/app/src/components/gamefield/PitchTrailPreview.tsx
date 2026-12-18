import React, { useEffect, useMemo } from 'react';
import * as THREE from 'three';
import { useFrame } from '@react-three/fiber';

import {
  buildPitchTrailProfile,
  buildPitchTrailSegments,
  samplePitchTrailMarkers,
  type PitchTrailPreviewInput,
} from './pitchTrailProfile';

interface PitchTrailScene {
  objects: THREE.Object3D[];
  pulseMaterials: Array<{ material: THREE.Material; baseOpacity: number }>;
  disposables: Array<{ dispose: () => void }>;
  flowSpeed: number;
}

function toVector(point: { x: number; y: number; z: number }): THREE.Vector3 {
  return new THREE.Vector3(point.x, point.y, point.z);
}

function buildTrailScene(input: PitchTrailPreviewInput): PitchTrailScene {
  const profile = buildPitchTrailProfile(input);
  const { style, samples } = profile;
  const objects: THREE.Object3D[] = [];
  const pulseMaterials: Array<{ material: THREE.Material; baseOpacity: number }> = [];
  const disposables: Array<{ dispose: () => void }> = [];

  const addPulseMaterial = (material: THREE.Material, baseOpacity: number) => {
    disposables.push(material);
    pulseMaterials.push({ material, baseOpacity });
  };

  const points = samples.map(toVector);

  if (style.linePattern === 'solid' && points.length >= 2) {
    const curve = new THREE.CatmullRomCurve3(points);
    const tubeGeometry = new THREE.TubeGeometry(
      curve,
      40,
      Math.max(0.045, style.widthFt * 0.5),
      6,
      false,
    );
    const tubeMaterial = new THREE.MeshBasicMaterial({
      color: style.primaryColor,
      transparent: true,
      opacity: style.opacity,
      depthWrite: false,
    });
    disposables.push(tubeGeometry);
    addPulseMaterial(tubeMaterial, style.opacity);
    objects.push(new THREE.Mesh(tubeGeometry, tubeMaterial));
  } else {
    const segments = buildPitchTrailSegments(
      samples,
      style.dashOnFt,
      style.dashOffFt,
    );
    const positions = new Float32Array(segments.length * 6);
    segments.forEach(([start, end], index) => {
      positions[index * 6] = start.x;
      positions[index * 6 + 1] = start.y;
      positions[index * 6 + 2] = start.z;
      positions[index * 6 + 3] = end.x;
      positions[index * 6 + 4] = end.y;
      positions[index * 6 + 5] = end.z;
    });
    const lineGeometry = new THREE.BufferGeometry();
    lineGeometry.setAttribute(
      'position',
      new THREE.BufferAttribute(positions, 3),
    );
    const lineMaterial = new THREE.LineBasicMaterial({
      color: style.primaryColor,
      transparent: true,
      opacity: style.opacity,
      depthWrite: false,
    });
    disposables.push(lineGeometry);
    addPulseMaterial(lineMaterial, style.opacity);
    const lines = new THREE.LineSegments(lineGeometry, lineMaterial);
    lines.frustumCulled = false;
    objects.push(lines);
  }

  const markers = samplePitchTrailMarkers(samples, style.markerSpacingFt);
  if (markers.length > 0) {
    const markerPositions = new Float32Array(markers.length * 3);
    markers.forEach((marker, index) => {
      markerPositions[index * 3] = marker.x;
      markerPositions[index * 3 + 1] = marker.y;
      markerPositions[index * 3 + 2] = marker.z;
    });
    const markerGeometry = new THREE.BufferGeometry();
    markerGeometry.setAttribute(
      'position',
      new THREE.BufferAttribute(markerPositions, 3),
    );
    const markerBaseOpacity = Math.min(0.95, style.opacity + 0.1);
    const markerMaterial = new THREE.PointsMaterial({
      color: style.accentColor,
      size: Math.max(0.12, style.markerSizeFt * 2.4),
      sizeAttenuation: true,
      transparent: true,
      opacity: markerBaseOpacity,
      depthWrite: false,
    });
    disposables.push(markerGeometry);
    addPulseMaterial(markerMaterial, markerBaseOpacity);
    const markerPoints = new THREE.Points(markerGeometry, markerMaterial);
    markerPoints.frustumCulled = false;
    objects.push(markerPoints);
  }

  if (style.tunnelGuide) {
    const [referenceStart, referenceEnd] = profile.referenceLine;
    const guideGeometry = new THREE.BufferGeometry().setFromPoints([
      toVector(referenceStart),
      toVector(referenceEnd),
    ]);
    const guideMaterial = new THREE.LineBasicMaterial({
      color: '#94A3B8',
      transparent: true,
      opacity: 0.2,
      depthWrite: false,
    });
    disposables.push(guideGeometry, guideMaterial);
    const guide = new THREE.Line(guideGeometry, guideMaterial);
    guide.frustumCulled = false;
    objects.push(guide);
  }

  if (style.endEmphasis) {
    const plate = points[points.length - 1];
    const endGeometry = new THREE.SphereGeometry(
      Math.max(0.09, style.markerSizeFt * 1.9),
      10,
      10,
    );
    const endMaterial = new THREE.MeshBasicMaterial({
      color: style.accentColor,
      transparent: true,
      opacity: 0.7,
      depthWrite: false,
    });
    disposables.push(endGeometry);
    addPulseMaterial(endMaterial, 0.7);
    const endMarker = new THREE.Mesh(endGeometry, endMaterial);
    endMarker.position.copy(plate);
    objects.push(endMarker);
  }

  const releaseGeometry = new THREE.SphereGeometry(0.11, 12, 12);
  const releaseMaterial = new THREE.MeshBasicMaterial({
    color: style.primaryColor,
    transparent: true,
    opacity: 0.85,
    depthWrite: false,
  });
  disposables.push(releaseGeometry);
  addPulseMaterial(releaseMaterial, 0.85);
  const releaseMarker = new THREE.Mesh(releaseGeometry, releaseMaterial);
  releaseMarker.position.copy(points[0]);
  objects.push(releaseMarker);

  return {
    objects,
    pulseMaterials,
    disposables,
    flowSpeed: style.flowSpeed,
  };
}

export function PitchTrailPreview({
  preview,
}: {
  preview: PitchTrailPreviewInput | null;
}) {
  const trailScene = useMemo<PitchTrailScene | null>(() => {
    if (!preview) return null;
    return buildTrailScene(preview);
  }, [
    preview,
    preview?.pitch,
    preview?.pitcherHand,
    preview?.release[0],
    preview?.release[1],
    preview?.release[2],
    preview?.target.x,
    preview?.target.z,
    preview?.effectiveness,
  ]);

  useEffect(
    () => () => {
      if (!trailScene) return;
      trailScene.disposables.forEach((resource) => resource.dispose());
    },
    [trailScene],
  );

  useFrame(({ clock }) => {
    if (!trailScene) return;
    const pulse =
      0.86 + 0.14 * Math.sin(clock.elapsedTime * 2.6 * trailScene.flowSpeed);
    trailScene.pulseMaterials.forEach(({ material, baseOpacity }) => {
      const materialWithOpacity = material as THREE.Material & { opacity: number };
      materialWithOpacity.opacity = baseOpacity * pulse;
    });
  });

  if (!trailScene) return null;

  return (
    <>
      {trailScene.objects.map((object) => (
        <primitive key={object.uuid} object={object} />
      ))}
    </>
  );
}
