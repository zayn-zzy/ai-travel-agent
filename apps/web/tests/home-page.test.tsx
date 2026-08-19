import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import HomePage from "@/app/page";

describe("HomePage", () => {
  it("renders the application shell", () => {
    render(<HomePage />);

    const heading = screen.getByRole("heading", {
      level: 1,
      name: "AI Travel Planner",
    });

    expect(heading.textContent).toBe("AI Travel Planner");
    expect(screen.getByText("工程骨架已就绪")).toBeTruthy();
  });
});
