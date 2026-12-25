import type { Config } from "tailwindcss";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        studio: {
          bg: "#0C0B09",
          base: "#12100E",
          secondary: "#191612",
          surface: "#211C17",
          elevated: "#292119",
          border: "#362C22",
          amber: "#E6A94E",
          copper: "#C87A42",
          rust: "#A94E35",
          burgundy: "#8A3F40",
          sand: "#D5C09C",
          ivory: "#F1E5D0",
        },
      },
      fontFamily: {
        display: ['"Cormorant Garamond"', "Georgia", "serif"],
        sans: ['"Plus Jakarta Sans"', "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', "monospace"],
      },
      boxShadow: {
        studio: "0 24px 64px rgba(0, 0, 0, 0.7)",
        console: "inset 0 1px 0 rgba(241, 229, 208, 0.05), 0 18px 45px rgba(0, 0, 0, 0.65)",
        amberGlow: "0 0 36px rgba(230, 169, 78, 0.16)",
      },
    },
  },
  plugins: [],
} satisfies Config;
