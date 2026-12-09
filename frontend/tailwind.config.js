/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        navy: {
          950: "#071324",
          900: "#0B192C",
          800: "#13294B",
          700: "#1E3A5F",
        },
      },
    },
  },
  plugins: [],
};
