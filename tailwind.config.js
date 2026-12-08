export default {
  content: ["./index.html", "./App.tsx", "./components/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        "primary": "#11c4d4",
        "background-light": "#f6f8f8",
        "background-dark": "#080c0d",
        "surface-dark": "#131b1d",
        "ochre": "#d9a441",
        "purple": "#9d4edd",
        "mineral": "#7aa0a0",
      },
      fontFamily: {
        "display": ["Manrope", "sans-serif"],
        "serif": ["'Noto Serif SC'", "'Songti SC'", "'STSong'", "serif"],
      },
      backgroundImage: {
        'shanshui-gradient': 'linear-gradient(to bottom, #080c0d 0%, #0d1416 100%)',
      },
      boxShadow: {
        'glow-cyan': '0 0 15px rgba(17, 196, 212, 0.3)',
        'glow-ochre': '0 0 15px rgba(217, 164, 65, 0.2)',
        'glow-purple': '0 0 15px rgba(157, 78, 221, 0.2)',
      }
    },
  },
};
