/** §16.1 — these are decisions, not suggestions. Mirrored in app/branding.py. */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        greenstone: { 900: '#121512', 800: '#1B201B' },
        bone: '#E8E6DF',
        'assay-gold': '#C9A227',
        'core-copper': '#B87350',
        'vein-green': '#6FA176',
        'oxide-red': '#C24E3A',
        'amber-flag': '#D98E32',
      },
      fontFamily: {
        display: ['Archivo', 'sans-serif'],
        body: ['Inter', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'monospace'],
      },
    },
  },
  plugins: [],
}
