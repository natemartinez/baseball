import { Asset } from 'expo-asset';
import { Platform } from 'react-native';

const YANKEE_CAP_MODULE = require('../../../assets/yankee-cap.glb');

export function resolveYankeeCapUri(): Promise<string> {
  const mod: unknown = YANKEE_CAP_MODULE;
  if (typeof mod === 'string') return Promise.resolve(mod);
  if (
    Platform.OS === 'web' &&
    mod &&
    typeof mod === 'object' &&
    typeof (mod as { uri?: unknown }).uri === 'string'
  ) {
    return Promise.resolve((mod as { uri: string }).uri);
  }
  const asset = Asset.fromModule(mod as number | string);
  return asset.downloadAsync().then(() => asset.localUri ?? asset.uri);
}
