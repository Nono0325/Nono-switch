/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: [
    './index.html',
    './src/**/*.{vue,js,ts,jsx,tsx}'
  ],
  theme: {
    extend: {
      colors: {
        rack: {
          dark: '#0a0f1d',
          panel: '#131b2e',
          border: '#1e293b',
          accent: '#38bdf8'
        }
      }
    }
  },
  plugins: []
}
