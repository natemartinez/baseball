import { Asset } from 'expo-asset';
import { Platform } from 'react-native';

const BASEBALL_BAT_MODULE = require('../../../assets/baseball-bat.glb');

export function resolveBaseballBatUri(): Promise<string> {
  const mod: unknown = BASEBALL_BAT_MODULE;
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
