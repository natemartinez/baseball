import React, { useEffect } from 'react';
import { BaseballSimScreen } from './src/screens/BaseballSimScreen';
import { ensureWebFontsLoaded } from './src/theme/fonts';

export default function App() {
  useEffect(() => {
    ensureWebFontsLoaded();
  }, []);

  return <BaseballSimScreen />;
}
