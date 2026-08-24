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
    expect(screen.getByText("日本自由行需求助手")).toBeTruthy();
    expect(screen.getByRole("link", { name: "登录并创建旅行需求" }).getAttribute("href")).toBe(
      "/api/auth/login",
    );
    expect(screen.getByRole("link", { name: "先填写本地草稿" })).toBeTruthy();
  });
});
