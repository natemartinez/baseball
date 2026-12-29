import { Asset } from 'expo-asset';

const BASEBALL_MODULE = require('../../../assets/baseball-runtime.glb');

export function resolveBaseballUri(): Promise<string> {
  const mod: unknown = BASEBALL_MODULE;
  if (typeof mod === 'string') return Promise.resolve(mod);
  if (
    mod &&
    typeof mod === 'object' &&
    typeof (mod as { uri?: unknown }).uri === 'string'
  ) {
    return Promise.resolve((mod as { uri: string }).uri);
  }
  const asset = Asset.fromModule(mod as number | string);
  return asset.downloadAsync().then(() => asset.localUri ?? asset.uri);
}
