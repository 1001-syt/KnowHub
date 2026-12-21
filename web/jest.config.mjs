import nextJest from "next/jest.js";
export default nextJest({ dir: "./" })({
  testEnvironment: "jsdom",
  testMatch: ["**/__tests__/**/*.test.tsx"],
});
