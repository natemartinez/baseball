import { Asset } from 'expo-asset';
import { Platform } from 'react-native';

const METS_CAP_MODULE = require('../../../assets/mets-cap-runtime.glb');

export function resolveMetsCapUri(): Promise<string> {
  const mod: unknown = METS_CAP_MODULE;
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
