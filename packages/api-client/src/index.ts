import createClient, { type ClientOptions } from "openapi-fetch";

import type { components, paths } from "./generated/schema.js";

export type ProblemDetails =
  paths["/api/v1/trips"]["post"]["responses"]["4XX"]["content"]["application/problem+json"];
export type TripCreate = components["schemas"]["TripCreate"];
export type TripParticipantInput = components["schemas"]["ParticipantInput"];
export type TripPreferenceInput = components["schemas"]["PreferenceInput"];
export type TripResponse = components["schemas"]["TripResponse"];
export type TravelPlannerPaths = paths;

/** Build a fetch client whose paths, bodies, and responses come only from OpenAPI. */
export function createTravelPlannerClient(options: ClientOptions) {
  return createClient<paths>(options);
}

export type TravelPlannerClient = ReturnType<typeof createTravelPlannerClient>;
