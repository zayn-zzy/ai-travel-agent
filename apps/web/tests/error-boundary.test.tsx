import { fireEvent, render, screen } from "@testing-library/react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import ErrorBoundary from "@/app/error";
import GlobalErrorBoundary from "@/app/global-error";

describe("ErrorBoundary", () => {
  it("shows a safe fallback and retries without exposing the exception", () => {
    const reset = vi.fn();
    const error = Object.assign(new Error("private provider response"), {
      digest: "safe-reference-123",
    });

    render(<ErrorBoundary error={error} reset={reset} />);

    expect(
      screen.getByRole("heading", { level: 1, name: "我们没有完成这次请求" }),
    ).toBeTruthy();
    expect(screen.getByText("错误参考：safe-reference-123")).toBeTruthy();
    expect(screen.queryByText("private provider response")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "重试" }));

    expect(reset).toHaveBeenCalledOnce();
  });

  it("renders the global boundary without exposing the exception", () => {
    const error = Object.assign(new Error("private global exception"), {
      digest: "safe-global-reference",
    });

    const markup = renderToStaticMarkup(
      <GlobalErrorBoundary error={error} reset={vi.fn()} />,
    );

    expect(markup).toContain("我们没有完成这次请求");
    expect(markup).toContain("safe-global-reference");
    expect(markup).not.toContain("private global exception");
  });

  it("omits an untrusted digest instead of displaying arbitrary text", () => {
    const error = Object.assign(new Error("private client exception"), {
      digest: "unsafe digest: private-digest-value",
    });

    render(<ErrorBoundary error={error} reset={vi.fn()} />);

    expect(screen.queryByText(/private-digest-value/)).toBeNull();
    expect(screen.queryByText(/private client exception/)).toBeNull();
  });
});
