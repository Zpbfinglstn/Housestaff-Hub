import { createContext, useCallback, useContext, useState } from 'react';
import { saveSetting } from '../lib/storage';

const ThemeContext = createContext(null);

export function ThemeProvider({ children }) {
  // public/theme.js has already set the class from the stored choice or the system setting.
  const [dark, setDark] = useState(() => document.documentElement.classList.contains('dark'));

  const toggle = useCallback(() => {
    const next = !document.documentElement.classList.contains('dark');
    document.documentElement.classList.toggle('dark', next);
    saveSetting('theme', next ? 'dark' : 'light');
    setDark(next);
  }, []);

  return <ThemeContext.Provider value={{ dark, toggle }}>{children}</ThemeContext.Provider>;
}

export function useTheme() {
  return useContext(ThemeContext);
}
