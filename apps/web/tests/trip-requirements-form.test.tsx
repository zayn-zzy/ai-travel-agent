import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TripRequirementsForm } from "@/features/trips/requirements/trip-requirements-form";
import { TripDraftProvider } from "@/features/trips/requirements/trip-draft-provider";

const navigation = vi.hoisted(() => ({ push: vi.fn() }));

vi.mock("next/navigation", () => ({
  useRouter: () => navigation,
}));

describe("TripRequirementsForm", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    navigation.push.mockClear();
  });

  it("uses semantic groups and returns focus to the first invalid field", async () => {
    renderForm();

    await screen.findByRole("group", { name: "基本信息" });
    fireEvent.submit(screen.getByRole("form", { name: "旅行需求表单" }));

    expect(screen.getByRole("alert").textContent).toContain("请填写目的地。");
    await waitFor(() => {
      expect(document.activeElement?.id).toBe("trip-destination");
    });
    expect(screen.getByLabelText("目的地").getAttribute("aria-invalid")).toBe("true");
  });

  it("advances every step through native form submission and opens confirmation", async () => {
    renderForm();

    await fillBasics();
    fireEvent.submit(screen.getByRole("form", { name: "旅行需求表单" }));
    await screen.findByRole("group", { name: "预算与人数" });

    fireEvent.change(screen.getByLabelText("总预算（最小货币单位）"), {
      target: { value: "300000" },
    });
    fireEvent.submit(screen.getByRole("form", { name: "旅行需求表单" }));
    await screen.findByRole("group", { name: "旅行偏好" });

    const confirmationButton = screen.getByRole("button", { name: "查看确认信息" });
    confirmationButton.focus();
    fireEvent.submit(screen.getByRole("form", { name: "旅行需求表单" }));

    expect(navigation.push).toHaveBeenCalledWith("/trips/new/confirm");
  });

  it("uses single-column mobile grids with wider-screen enhancements", async () => {
    renderForm();

    const grid = await screen.findByTestId("responsive-form-grid");
    expect(grid.className).toContain("grid-cols-1");
    expect(grid.className).toContain("sm:grid-cols-2");
    expect(screen.getByRole("button", { name: "继续" }).className).toContain("min-h-11");
  });

  it("keeps keyboard focus when a participant group is edited", async () => {
    renderForm();
    await fillBasics();
    fireEvent.submit(screen.getByRole("form", { name: "旅行需求表单" }));

    const ageGroup = await screen.findByLabelText("人员类型 1");
    ageGroup.focus();
    fireEvent.change(ageGroup, { target: { value: "senior" } });

    expect(document.activeElement).toBe(ageGroup);
    expect((ageGroup as HTMLSelectElement).value).toBe("senior");
  });

  it("restores draft values after the form tree is remounted", async () => {
    const firstRender = renderForm();
    const destination = await screen.findByLabelText("目的地");
    fireEvent.change(destination, { target: { value: "京都，日本" } });
    fireEvent.change(screen.getByLabelText("行程名称（可选）"), {
      target: { value: "京都文化之旅" },
    });

    await waitFor(() => {
      expect(window.sessionStorage.getItem("ai-travel-planner.trip-draft.v1")).toContain(
        "京都文化之旅",
      );
    });
    firstRender.unmount();
    renderForm();

    const restoredDestination = await screen.findByLabelText("目的地");
    expect((restoredDestination as HTMLInputElement).value).toBe("京都，日本");
    expect((screen.getByLabelText("行程名称（可选）") as HTMLInputElement).value).toBe(
      "京都文化之旅",
    );
  });
});

function renderForm() {
  return render(
    <TripDraftProvider>
      <TripRequirementsForm />
    </TripDraftProvider>,
  );
}

async function fillBasics() {
  await screen.findByLabelText("目的地");
  fireEvent.change(screen.getByLabelText("目的地"), { target: { value: "京都，日本" } });
  fireEvent.change(screen.getByLabelText("出发日期"), { target: { value: "2026-10-10" } });
  fireEvent.change(screen.getByLabelText("结束日期"), { target: { value: "2026-10-13" } });
}
