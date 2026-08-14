/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        forge: {
          50:  "#f5f7fb",
          100: "#e9eef7",
          200: "#cbd6ea",
          400: "#5d7bb4",
          500: "#3c5d9a",
          600: "#2e487a",
          700: "#243a64",
          900: "#13203a",
        },
      },
      fontFamily: {
        sans: ['"Inter"', "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};
