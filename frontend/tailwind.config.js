/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        ink: {
          50: '#f7f3ee',
          100: '#ebe4d8',
          200: '#d6c7b0',
          300: '#bfa684',
          400: '#a98961',
          500: '#8b6d4a',
          600: '#70573c',
          700: '#584434',
          800: '#4a3a2f',
          900: '#3e312b',
          950: '#231b17',
        },
        vermillion: {
          50: '#fef3f2',
          100: '#fde5e3',
          200: '#fdcfcc',
          300: '#faaaa5',
          400: '#f57a72',
          500: '#e94f44',
          600: '#d63328',
          700: '#b3271e',
          800: '#94241c',
          900: '#7b241e',
          950: '#430e0a',
        },
        gold: {
          50: '#fdfaed',
          100: '#f9f0cc',
          200: '#f3e094',
          300: '#edcb5c',
          400: '#e8b836',
          500: '#d99b1f',
          600: '#c07818',
          700: '#a05717',
          800: '#83451a',
          900: '#6c3919',
          950: '#3e1d09',
        },
      },
      fontFamily: {
        serif: ['"Noto Serif SC"', '"Source Han Serif SC"', '"Songti SC"', 'SimSun', '"Noto Serif CJK SC"', 'serif'],
        sans: ['"Noto Sans SC"', '"Source Han Sans SC"', '"PingFang SC"', '"Microsoft YaHei"', '"Noto Sans CJK SC"', 'sans-serif'],
      },
    },
  },
  plugins: [],
}
