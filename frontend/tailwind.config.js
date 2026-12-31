import plugin from 'tailwindcss/plugin';

const token = (name) => `rgb(var(--${name}) / <alpha-value>)`;

/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        // Semantic tokens: they switch with the theme by themselves, so new
        // code never needs a `dark:` pair. Values live in src/index.css.
        canvas: token('canvas'), // page background
        surface: token('surface'), // cards, inputs, sidebar
        raised: token('raised'), // hover, table head, quiet fills
        line: token('line'), // borders and dividers
        ink: token('ink'), // main text
        muted: token('muted'), // secondary text
        accent: token('accent'), // links, active items, icons
        'accent-soft': token('accent-soft'), // fill behind accent text
        // Brand scale. Teal, because shift types already use blue, amber, violet and red.
        primary: {
          50: '#effaf8',
          100: '#d6f1ed',
          200: '#aee2db',
          300: '#7dccc4',
          400: '#45aea6',
          500: '#21918a',
          600: '#14746f',
          700: '#125d5a',
          800: '#124a49',
          900: '#123e3d',
          950: '#052524',
        },
        // Neutral ramp tuned to the tokens, for the older pages that use `slate-*`.
        slate: {
          50: '#f5f7f8',
          100: '#eff3f4',
          200: '#dde3e6',
          300: '#c3cdd2',
          400: '#98a7b0',
          500: '#5f6f79',
          600: '#46555e',
          700: '#2e3a42',
          800: '#202a31',
          900: '#161e24',
          950: '#0d1318',
        },
      },
      fontFamily: {
        sans: ['"Inter Variable"', 'system-ui', '-apple-system', 'Segoe UI', 'sans-serif'],
      },
      boxShadow: {
        overlay: '0 16px 48px -12px rgb(8 20 26 / 0.35)',
      },
      animation: {
        'fade-in': 'fadeIn 0.15s ease-out',
        'slide-up': 'slideUp 0.2s ease-out',
      },
      keyframes: {
        fadeIn: { '0%': { opacity: '0' }, '100%': { opacity: '1' } },
        slideUp: {
          '0%': { opacity: '0', transform: 'translateY(6px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
      },
    },
  },
  plugins: [
    // `touch:h-10` applies on phones and tablets only.
    plugin(({ addVariant }) => addVariant('touch', '@media (pointer: coarse)')),
  ],
};
