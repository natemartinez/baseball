export function resolveYankeeCapUri(): Promise<string> {
  if (typeof document !== 'undefined' && document.baseURI) {
    return Promise.resolve(new URL('./yankee-cap.glb', document.baseURI).href);
  }
  return Promise.resolve('/yankee-cap.glb');
}
