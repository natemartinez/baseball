import { Platform } from 'react-native';

export const GOOGLE_FONTS_STYLESHEET_URL =
  'https://fonts.googleapis.com/css2?family=Chakra+Petch:ital,wght@0,300;0,400;0,500;0,600;0,700;1,300;1,400;1,500;1,600;1,700&family=Rajdhani:wght@300;400;500;600;700&display=swap';

export const PLAYER_NAME_FONT =
  Platform.OS === 'web' ? '"Chakra Petch", sans-serif' : undefined;

export const PITCH_NAME_FONT =
  Platform.OS === 'web' ? '"Rajdhani", sans-serif' : undefined;

export function ensureWebFontsLoaded(): void {
  if (Platform.OS !== 'web' || typeof document === 'undefined') {
    return;
  }
  const existing = document.querySelector(
    `link[href="${GOOGLE_FONTS_STYLESHEET_URL}"]`,
  );
  if (existing) {
    return;
  }

  const preconnectApi = document.createElement('link');
  preconnectApi.rel = 'preconnect';
  preconnectApi.href = 'https://fonts.googleapis.com';
  document.head.appendChild(preconnectApi);

  const preconnectStatic = document.createElement('link');
  preconnectStatic.rel = 'preconnect';
  preconnectStatic.href = 'https://fonts.gstatic.com';
  preconnectStatic.crossOrigin = 'anonymous';
  document.head.appendChild(preconnectStatic);

  const stylesheet = document.createElement('link');
  stylesheet.rel = 'stylesheet';
  stylesheet.href = GOOGLE_FONTS_STYLESHEET_URL;
  document.head.appendChild(stylesheet);
}
