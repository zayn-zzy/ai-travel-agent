import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type {
  GoogleAdvancedMarkerInstance,
  GoogleLatLng,
  GoogleLatLngBoundsInstance,
  GoogleMapInstance,
  GoogleMapsEventListener,
  GoogleMapsNamespace,
} from "@/features/plans/google-maps";
import { PlanResults } from "@/features/plans/plan-results";

import { planVersion } from "./plan-fixtures";

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("PlanResults", () => {
  it("keeps the complete timeline usable when the map cannot load", async () => {
    const baseVersion = planVersion();
    const version = planVersion({
      budget: { ...baseVersion.budget, status: "unknown" },
      summary: "<img src=x onerror=alert('xss')>",
    });
    render(
      <PlanResults
        mapLoader={async () => {
          throw new Error("browser key unavailable");
        }}
        version={version}
      />,
    );

    expect(screen.getByRole("heading", { name: "京都文化" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "金阁寺" })).toBeTruthy();
    expect(screen.getByText(/从上一站：公共交通约 25 分钟/)).toBeTruthy();
    expect(screen.getByText("1→2 · 公共交通 · 约 25 分钟")).toBeTruthy();
    expect(screen.queryByText(/约 10 分钟/)).toBeNull();
    expect(screen.getByText("远期气候估计")).toBeTruthy();
    expect(screen.getByText("费用估算")).toBeTruthy();
    expect(screen.getByText("范围估算（未提供预算上限对比）")).toBeTruthy();
    expect(screen.getByText("逐项费用与计价口径")).toBeTruthy();
    expect(screen.getByText("景点门票")).toBeTruthy();
    expect(screen.getByText(/计价口径：每次 × 1 · 置信度 规则引擎重算/)).toBeTruthy();
    expect(screen.getByText("远期日期仅提供气候参考值，请在临近出发时再次确认天气。")).toBeTruthy();
    expect(screen.getByText("部分地点缺少可靠营业时间，请在出发前向场所确认。")).toBeTruthy();
    expect(screen.getAllByText("Google Maps").length).toBeGreaterThan(0);
    expect(screen.getByText(/有效期至/)).toBeTruthy();
    expect(screen.getByText("<img src=x onerror=alert('xss')>")).toBeTruthy();
    expect(document.querySelector("img")).toBeNull();

    await screen.findByText("地图暂时不可用");
    expect(screen.getByRole("heading", { name: "金阁寺" })).toBeTruthy();
    expect(screen.getByText(/连接线仅表示访问顺序，不是导航路径/)).toBeTruthy();
    expect(screen.getByTestId("itinerary-map").parentElement?.className).toContain("grid-cols-1");
  });

  it("uses numbered advanced markers, an ordered connector, and focuses a selected item", async () => {
    vi.stubEnv("NEXT_PUBLIC_GOOGLE_MAPS_MAP_ID", "test-map-id");
    const markerTitles: string[] = [];
    const markerGlyphs: string[] = [];
    const clickHandlers: Array<() => void> = [];
    const connectedPaths: Array<readonly GoogleLatLng[]> = [];

    const maps = createMapsNamespace({
      clickHandlers,
      connectedPaths,
      markerGlyphs,
      markerTitles,
    });
    render(<PlanResults mapLoader={async () => maps} version={planVersion()} />);

    await screen.findByText("2 个有坐标地点");
    await waitForMarkers(markerTitles);
    expect(markerTitles).toEqual(["1. 金阁寺", "2. 午餐"]);
    expect(markerGlyphs).toEqual(["1", "2"]);
    expect(connectedPaths).toHaveLength(1);
    expect(connectedPaths[0]).toHaveLength(2);

    clickHandlers[0]?.();
    expect(document.activeElement?.id).toBe("plan-item-item-1");
  });

  it("shows the list-only fallback when coordinates are absent", async () => {
    const version = planVersion({
      days: planVersion().days.map((day) => ({
        ...day,
        items: day.items.map((item) => ({ ...item, latitude: null, longitude: null })),
      })),
    });
    const loader = vi.fn(async () => createMapsNamespace({
      clickHandlers: [],
      connectedPaths: [],
      markerGlyphs: [],
      markerTitles: [],
    }));

    render(<PlanResults mapLoader={loader} version={version} />);

    await screen.findByText("当日地点暂无可用坐标");
    expect(loader).not.toHaveBeenCalled();
    expect(screen.getByRole("heading", { name: "金阁寺" })).toBeTruthy();
  });

  it("uses safe readable copy for an unknown warning code", () => {
    render(
      <PlanResults
        version={planVersion({
          warnings: [{
            code: "future_warning",
            message: "raw backend detail must not be rendered",
            severity: "warning",
          }],
        })}
      />,
    );

    expect(screen.getByText("部分信息暂时无法核实，请在出发前再次确认。")).toBeTruthy();
    expect(screen.queryByText("raw backend detail must not be rendered")).toBeNull();
  });

  it("renders item timestamps in the persisted destination timezone", () => {
    const base = planVersion();
    const version = planVersion({
      days: base.days.map((day) => ({
        ...day,
        items: day.items.map((item, index) => index === 0
          ? {
              ...item,
              endAt: "2026-10-10T01:30:00Z",
              startAt: "2026-10-10T00:00:00Z",
            }
          : item),
      })),
      timezone: "Asia/Tokyo",
    });

    render(<PlanResults mapLoader={async () => Promise.reject(new Error("unused"))} version={version} />);

    expect(screen.getByText("09:00–10:30")).toBeTruthy();
  });
});

async function waitForMarkers(markerTitles: readonly string[]): Promise<void> {
  await vi.waitFor(() => expect(markerTitles).toHaveLength(2));
}

function createMapsNamespace(recorders: Readonly<{
  clickHandlers: Array<() => void>;
  connectedPaths: Array<readonly GoogleLatLng[]>;
  markerGlyphs: string[];
  markerTitles: string[];
}>): GoogleMapsNamespace {
  class FakeMap implements GoogleMapInstance {
    fitBounds = vi.fn();
    setCenter = vi.fn();
    setZoom = vi.fn();

    constructor(
      element: HTMLElement,
      options: Readonly<{
        center: GoogleLatLng;
        clickableIcons: boolean;
        fullscreenControl: boolean;
        mapId: string;
        mapTypeControl: boolean;
        streetViewControl: boolean;
        zoom: number;
      }>,
    ) {
      void element;
      void options;
    }
  }

  class FakeBounds implements GoogleLatLngBoundsInstance {
    extend = vi.fn();
  }

  class FakePin {
    readonly element = document.createElement("span");

    constructor(options: Readonly<{
      background: string;
      borderColor: string;
      glyph: string;
      glyphColor: string;
    }>) {
      recorders.markerGlyphs.push(options.glyph);
    }
  }

  class FakeAdvancedMarker implements GoogleAdvancedMarkerInstance {
    map: GoogleMapInstance | null;

    constructor(options: Readonly<{
      content: HTMLElement;
      gmpClickable: boolean;
      map: GoogleMapInstance;
      position: GoogleLatLng;
      title: string;
    }>) {
      this.map = options.map;
      recorders.markerTitles.push(options.title);
    }

    addListener(_eventName: "click", handler: () => void): GoogleMapsEventListener {
      recorders.clickHandlers.push(handler);
      return { remove: vi.fn() };
    }
  }

  class FakePolyline {
    constructor(options: Readonly<{
      geodesic: boolean;
      map: GoogleMapInstance;
      path: readonly GoogleLatLng[];
      strokeColor: string;
      strokeOpacity: number;
      strokeWeight: number;
    }>) {
      recorders.connectedPaths.push(options.path);
    }

    setMap = vi.fn();
  }

  return {
    LatLngBounds: FakeBounds,
    Map: FakeMap,
    Polyline: FakePolyline,
    marker: {
      AdvancedMarkerElement: FakeAdvancedMarker,
      PinElement: FakePin,
    },
  };
}
