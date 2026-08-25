"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import {
  loadGoogleMaps,
  type GoogleAdvancedMarkerInstance,
  type GoogleMapArtifact,
  type GoogleMapsEventListener,
  type GoogleMapsLoader,
} from "./google-maps";
import type { PlanDay, PlanItem } from "./types";

type ItineraryMapProps = Readonly<{
  day: PlanDay;
  loader?: GoogleMapsLoader | undefined;
  onSelectItem: (itemId: string) => void;
}>;

type MapState = "loading" | "ready" | "unavailable" | "no_coordinates";

export function ItineraryMap({
  day,
  loader = loadGoogleMaps,
  onSelectItem,
}: ItineraryMapProps) {
  const container = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<MapState>("loading");
  const locatedItems = useMemo(
    () => day.items.filter(hasCoordinates),
    [day.items],
  );

  useEffect(() => {
    const element = container.current;
    if (locatedItems.length === 0 || element === null) {
      setState("no_coordinates");
      return;
    }

    let disposed = false;
    const artifacts: GoogleMapArtifact[] = [];
    const markers: GoogleAdvancedMarkerInstance[] = [];
    const listeners: GoogleMapsEventListener[] = [];
    setState("loading");

    void loader()
      .then((maps) => {
        if (disposed) {
          return;
        }
        const first = locatedItems[0];
        if (first === undefined || first.latitude === null || first.longitude === null) {
          setState("no_coordinates");
          return;
        }
        const firstPosition = { lat: first.latitude, lng: first.longitude };
        const map = new maps.Map(element, {
          center: firstPosition,
          clickableIcons: false,
          fullscreenControl: false,
          mapId: requireMapId(),
          mapTypeControl: false,
          streetViewControl: false,
          zoom: 13,
        });
        const bounds = new maps.LatLngBounds();
        const positions = locatedItems.flatMap((item) => {
          if (item.latitude === null || item.longitude === null) {
            return [];
          }
          const position = { lat: item.latitude, lng: item.longitude };
          bounds.extend(position);
          const pin = new maps.marker.PinElement({
            background: "#67e8f9",
            borderColor: "#0e7490",
            glyph: String(item.sequence),
            glyphColor: "#020617",
          });
          const marker = new maps.marker.AdvancedMarkerElement({
            content: pin.element,
            gmpClickable: true,
            map,
            position,
            title: `${item.sequence}. ${item.name}`,
          });
          markers.push(marker);
          listeners.push(marker.addListener("click", () => onSelectItem(item.id)));
          return [position];
        });
        if (positions.length > 1) {
          artifacts.push(
            new maps.Polyline({
              geodesic: true,
              map,
              path: positions,
              strokeColor: "#22d3ee",
              strokeOpacity: 0.75,
              strokeWeight: 3,
            }),
          );
          map.fitBounds(bounds, 48);
        } else {
          map.setCenter(firstPosition);
          map.setZoom(14);
        }
        setState("ready");
      })
      .catch(() => {
        if (!disposed) {
          setState("unavailable");
        }
      });

    return () => {
      disposed = true;
      for (const listener of listeners) {
        listener.remove();
      }
      for (const marker of markers) {
        marker.map = null;
      }
      for (const artifact of artifacts) {
        artifact.setMap(null);
      }
    };
  }, [loader, locatedItems, onSelectItem]);

  return (
    <section
      aria-labelledby="itinerary-map-title"
      className="overflow-hidden rounded-3xl border border-white/10 bg-slate-900/80"
      data-testid="itinerary-map"
    >
      <div className="flex flex-col gap-2 border-b border-white/10 px-5 py-4 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h2 className="font-semibold text-slate-100" id="itinerary-map-title">
            当日地点顺序
          </h2>
          <p className="mt-1 text-xs leading-5 text-slate-400">
            编号与时间线一致；连接线仅表示访问顺序，不是导航路径。
          </p>
        </div>
        <span className="text-xs text-cyan-200">{locatedItems.length} 个有坐标地点</span>
      </div>
      <div className="relative min-h-72 sm:min-h-96">
        <div
          aria-hidden={state !== "ready"}
          className="absolute inset-0"
          data-testid="google-map-canvas"
          ref={container}
        />
        {state !== "ready" ? (
          <div className="relative z-10 flex min-h-72 items-center justify-center bg-slate-900 px-6 text-center sm:min-h-96">
            <MapFallback state={state} />
          </div>
        ) : null}
      </div>
    </section>
  );
}

function requireMapId(): string {
  const mapId = process.env.NEXT_PUBLIC_GOOGLE_MAPS_MAP_ID?.trim() ?? "";
  if (!/^[A-Za-z0-9_-]{6,255}$/.test(mapId)) {
    throw new Error("Google Maps map ID is unavailable");
  }
  return mapId;
}

function MapFallback({ state }: Readonly<{ state: MapState }>) {
  if (state === "loading") {
    return (
      <p aria-live="polite" className="text-sm text-slate-300" role="status">
        正在加载地图…
      </p>
    );
  }
  return (
    <div role="status">
      <p className="font-semibold text-amber-100">
        {state === "no_coordinates" ? "当日地点暂无可用坐标" : "地图暂时不可用"}
      </p>
      <p className="mt-2 text-sm leading-6 text-slate-300">
        完整时间线、交通信息、预算和来源仍可在地图旁正常查看。
      </p>
    </div>
  );
}

function hasCoordinates(
  item: PlanItem,
): item is PlanItem & Readonly<{ latitude: number; longitude: number }> {
  return item.latitude !== null && item.longitude !== null;
}
