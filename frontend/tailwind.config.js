/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        oneok: {
          DEFAULT: "#003594",
          dark: "#002469",
          light: "#1d4ed8",
        },
      },
    },
  },
  plugins: [],
};
