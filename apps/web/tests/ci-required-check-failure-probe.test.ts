import { expect, it } from "vitest";

it("proves a failed required check blocks merging", () => {
  expect("required-check-failure-probe").toBe("passing");
});
