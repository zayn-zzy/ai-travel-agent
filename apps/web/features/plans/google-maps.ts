export type GoogleLatLng = Readonly<{ lat: number; lng: number }>;

export type GoogleMapInstance = Readonly<{
  fitBounds: (bounds: GoogleLatLngBoundsInstance, padding?: number) => void;
  setCenter: (center: GoogleLatLng) => void;
  setZoom: (zoom: number) => void;
}>;

export type GoogleLatLngBoundsInstance = Readonly<{
  extend: (position: GoogleLatLng) => void;
}>;

export type GoogleMapArtifact = Readonly<{ setMap: (map: GoogleMapInstance | null) => void }>;

export type GoogleMapsEventListener = Readonly<{ remove: () => void }>;

export type GoogleAdvancedMarkerInstance = {
  addListener: (eventName: "click", handler: () => void) => GoogleMapsEventListener;
  map: GoogleMapInstance | null;
};

export type GooglePinElementInstance = Readonly<{ element: HTMLElement }>;

export type GoogleMapsNamespace = Readonly<{
  LatLngBounds: new () => GoogleLatLngBoundsInstance;
  Map: new (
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
  ) => GoogleMapInstance;
  marker: Readonly<{
    AdvancedMarkerElement: new (
      options: Readonly<{
        content: HTMLElement;
        gmpClickable: boolean;
        map: GoogleMapInstance;
        position: GoogleLatLng;
        title: string;
      }>,
    ) => GoogleAdvancedMarkerInstance;
    PinElement: new (
      options: Readonly<{
        background: string;
        borderColor: string;
        glyph: string;
        glyphColor: string;
      }>,
    ) => GooglePinElementInstance;
  }>;
  Polyline: new (
    options: Readonly<{
      geodesic: boolean;
      map: GoogleMapInstance;
      path: readonly GoogleLatLng[];
      strokeColor: string;
      strokeOpacity: number;
      strokeWeight: number;
    }>,
  ) => GoogleMapArtifact;
}>;

export type GoogleMapsLoader = () => Promise<GoogleMapsNamespace>;

const CALLBACK_NAME = "__travelPlannerGoogleMapsReady";
const SCRIPT_ID = "travel-planner-google-maps";
const LOAD_TIMEOUT_MS = 10_000;
const PUBLIC_KEY_PATTERN = /^[A-Za-z0-9_-]{20,255}$/;
const MAP_ID_PATTERN = /^[A-Za-z0-9_-]{6,255}$/;

let loaderPromise: Promise<GoogleMapsNamespace> | null = null;

declare global {
  interface Window {
    __travelPlannerGoogleMapsReady?: () => void;
    google?: Readonly<{ maps?: GoogleMapsNamespace }>;
  }
}

export const loadGoogleMaps: GoogleMapsLoader = () => {
  if (typeof window === "undefined") {
    return Promise.reject(new Error("Google Maps is only available in the browser"));
  }
  if (window.google?.maps !== undefined) {
    return Promise.resolve(window.google.maps);
  }
  if (loaderPromise !== null) {
    return loaderPromise;
  }

  const apiKey = process.env.NEXT_PUBLIC_GOOGLE_MAPS_BROWSER_API_KEY?.trim() ?? "";
  const mapId = process.env.NEXT_PUBLIC_GOOGLE_MAPS_MAP_ID?.trim() ?? "";
  if (!PUBLIC_KEY_PATTERN.test(apiKey)) {
    return Promise.reject(new Error("Google Maps browser key is unavailable"));
  }
  if (!MAP_ID_PATTERN.test(mapId)) {
    return Promise.reject(new Error("Google Maps map ID is unavailable"));
  }

  loaderPromise = new Promise<GoogleMapsNamespace>((resolve, reject) => {
    let settled = false;
    const finish = (result: GoogleMapsNamespace | Error) => {
      if (settled) {
        return;
      }
      settled = true;
      clearTimeout(timeout);
      delete window.__travelPlannerGoogleMapsReady;
      if (result instanceof Error) {
        loaderPromise = null;
        reject(result);
      } else {
        resolve(result);
      }
    };
    const timeout = window.setTimeout(
      () => finish(new Error("Google Maps did not finish loading")),
      LOAD_TIMEOUT_MS,
    );
    window.__travelPlannerGoogleMapsReady = () => {
      const maps = window.google?.maps;
      finish(maps === undefined ? new Error("Google Maps did not initialize") : maps);
    };

    const previousScript = document.getElementById(SCRIPT_ID);
    if (previousScript !== null) {
      previousScript.remove();
    }
    const script = document.createElement("script");
    script.async = true;
    script.defer = true;
    script.id = SCRIPT_ID;
    script.referrerPolicy = "strict-origin-when-cross-origin";
    const parameters = new URLSearchParams({
      auth_referrer_policy: "origin",
      callback: CALLBACK_NAME,
      key: apiKey,
      libraries: "marker",
      loading: "async",
      map_ids: mapId,
      v: "weekly",
    });
    script.src = `https://maps.googleapis.com/maps/api/js?${parameters.toString()}`;
    script.onerror = () => finish(new Error("Google Maps failed to load"));
    document.head.append(script);
  });
  return loaderPromise;
};
