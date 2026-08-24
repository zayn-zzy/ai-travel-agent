// Generated from services/api/openapi.json. Do not edit by hand.

export interface paths {
    "/api/v1/trips": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List the current user's trips
         * @description Return a cursor page that cannot contain another user's trips.
         */
        get: operations["list_trips"];
        put?: never;
        /**
         * Create a trip requirement
         * @description Create a structured requirement owned by the authenticated user.
         */
        post: operations["create_trip"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/trips/{trip_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get one trip requirement
         * @description Read one owned requirement, including archived trips.
         */
        get: operations["get_trip"];
        put?: never;
        post?: never;
        /**
         * Archive one trip requirement
         * @description Archive instead of physically deleting an owned trip.
         */
        delete: operations["archive_trip"];
        options?: never;
        head?: never;
        /**
         * Update one trip requirement
         * @description Patch an owned, unarchived trip using its last observed revision.
         */
        patch: operations["update_trip"];
        trace?: never;
    };
    "/health/live": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Check process liveness
         * @description Confirm that the API process is alive.
         */
        get: operations["get_liveness_health_live_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/health/ready": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Check process readiness
         * @description Confirm that all currently configured dependencies are ready.
         */
        get: operations["get_readiness_health_ready_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /**
         * LivenessResponse
         * @description Response returned while the API process is alive.
         */
        LivenessResponse: {
            /**
             * Status
             * @default alive
             * @constant
             */
            status: "alive";
        };
        /**
         * MoneyInput
         * @description An exact amount expressed in the currency's minimum unit.
         */
        MoneyInput: {
            /** Amount Minor */
            amount_minor: number;
            /** Currency */
            currency: string;
        };
        /**
         * ParticipantAgeGroup
         * @description Privacy-preserving age bands used for itinerary constraints.
         * @enum {string}
         */
        ParticipantAgeGroup: "infant" | "child" | "adult" | "senior";
        /**
         * ParticipantInput
         * @description A privacy-preserving group of travelers with the same needs.
         */
        ParticipantInput: {
            age_group: components["schemas"]["ParticipantAgeGroup"];
            /** Count */
            count: number;
            /**
             * Mobility Profile
             * @default standard
             */
            mobility_profile: string;
        };
        /**
         * ParticipantResponse
         * @description Persisted participant group.
         */
        ParticipantResponse: {
            age_group: components["schemas"]["ParticipantAgeGroup"];
            /** Count */
            count: number;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Mobility Profile
             * @default standard
             */
            mobility_profile: string;
        };
        /**
         * PreferenceInput
         * @description A hard constraint or weighted soft travel preference.
         */
        PreferenceInput: {
            /** Category */
            category: string;
            /**
             * Hard Constraint
             * @default false
             */
            hard_constraint: boolean;
            /** Value */
            value: string;
            /**
             * Weight
             * @default 1
             */
            weight: number;
        };
        /**
         * PreferenceResponse
         * @description Persisted preference or hard constraint.
         */
        PreferenceResponse: {
            /** Category */
            category: string;
            /**
             * Hard Constraint
             * @default false
             */
            hard_constraint: boolean;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Value */
            value: string;
            /**
             * Weight
             * @default 1
             */
            weight: number;
        };
        /**
         * ReadinessResponse
         * @description Response returned when configured dependencies can serve traffic.
         */
        ReadinessResponse: {
            /** Checks */
            checks?: {
                [key: string]: "ready" | "not_ready";
            };
            /**
             * Status
             * @default ready
             * @enum {string}
             */
            status: "ready" | "not_ready";
        };
        /**
         * TripCreate
         * @description Create one structured trip requirement aggregate.
         */
        TripCreate: {
            budget: components["schemas"]["MoneyInput"];
            /** Destination */
            destination: string;
            /** Destination Place Id */
            destination_place_id?: string | null;
            /**
             * End Date
             * Format: date
             */
            end_date: string;
            /** @default moderate */
            pace: components["schemas"]["TripPace"];
            /** Party */
            party: components["schemas"]["ParticipantInput"][];
            /**
             * Preferences
             * @default []
             */
            preferences: components["schemas"]["PreferenceInput"][];
            /** Special Requirements */
            special_requirements?: string | null;
            /**
             * Start Date
             * Format: date
             */
            start_date: string;
            /**
             * Timezone
             * @default Asia/Tokyo
             */
            timezone: string;
            /** Title */
            title?: string | null;
        };
        /**
         * TripPace
         * @description Requested itinerary intensity.
         * @enum {string}
         */
        TripPace: "slow" | "moderate" | "active";
        /**
         * TripPage
         * @description Cursor-paginated trips owned by the authenticated user.
         */
        TripPage: {
            /** Items */
            items: components["schemas"]["TripResponse"][];
            /** Next Cursor */
            next_cursor?: string | null;
        };
        /**
         * TripResponse
         * @description Complete owner-visible travel requirement.
         */
        TripResponse: {
            budget: components["schemas"]["MoneyInput"];
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Destination */
            destination: string;
            /** Destination Place Id */
            destination_place_id: string | null;
            /**
             * End Date
             * Format: date
             */
            end_date: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            pace: components["schemas"]["TripPace"];
            /** Party */
            party: components["schemas"]["ParticipantResponse"][];
            /** Party Size */
            party_size: number;
            /** Preferences */
            preferences: components["schemas"]["PreferenceResponse"][];
            /** Revision */
            revision: number;
            /** Special Requirements */
            special_requirements: string | null;
            /**
             * Start Date
             * Format: date
             */
            start_date: string;
            status: components["schemas"]["TripStatus"];
            /** Timezone */
            timezone: string;
            /** Title */
            title: string;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
        };
        /**
         * TripStatus
         * @description Lifecycle states for an editable travel requirement.
         * @enum {string}
         */
        TripStatus: "draft" | "ready" | "archived";
        /**
         * TripUpdate
         * @description Patch editable trip fields with optimistic revision checking.
         */
        TripUpdate: {
            budget?: components["schemas"]["MoneyInput"] | null;
            /** Destination */
            destination?: string | null;
            /** Destination Place Id */
            destination_place_id?: string | null;
            /** End Date */
            end_date?: string | null;
            pace?: components["schemas"]["TripPace"] | null;
            /** Party */
            party?: components["schemas"]["ParticipantInput"][] | null;
            /** Preferences */
            preferences?: components["schemas"]["PreferenceInput"][] | null;
            /** Revision */
            revision: number;
            /** Special Requirements */
            special_requirements?: string | null;
            /** Start Date */
            start_date?: string | null;
            /** Timezone */
            timezone?: string | null;
            /** Title */
            title?: string | null;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    list_trips: {
        parameters: {
            query?: {
                cursor?: string | null;
                include_archived?: boolean;
                limit?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The request was rejected. */
            "4XX": {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TripPage"];
                };
            };
            /** @description The request failed schema validation. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
            /** @description The server could not complete the request. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
        };
    };
    create_trip: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TripCreate"];
            };
        };
        responses: {
            /** @description The request was rejected. */
            "4XX": {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TripResponse"];
                };
            };
            /** @description The request failed schema validation. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
            /** @description The server could not complete the request. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
        };
    };
    get_trip: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                trip_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The request was rejected. */
            "4XX": {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TripResponse"];
                };
            };
            /** @description The request failed schema validation. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
            /** @description The server could not complete the request. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
        };
    };
    archive_trip: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                trip_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The request was rejected. */
            "4XX": {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description The request failed schema validation. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
            /** @description The server could not complete the request. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
        };
    };
    update_trip: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                trip_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TripUpdate"];
            };
        };
        responses: {
            /** @description The request was rejected. */
            "4XX": {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TripResponse"];
                };
            };
            /** @description The request failed schema validation. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
            /** @description The server could not complete the request. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
        };
    };
    get_liveness_health_live_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The request was rejected. */
            "4XX": {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LivenessResponse"];
                };
            };
            /** @description The request failed schema validation. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
            /** @description The server could not complete the request. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
        };
    };
    get_readiness_health_ready_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The request was rejected. */
            "4XX": {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReadinessResponse"];
                };
            };
            /** @description The request failed schema validation. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
            /** @description The server could not complete the request. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/problem+json": {
                        /** Code */
                        code: string;
                        /** Detail */
                        detail: string;
                        /** Errors */
                        errors?: {
                            /** Error Type */
                            error_type: string;
                            /** Location */
                            location: string[];
                            /** Message */
                            message: string;
                        }[] | null;
                        /** Instance */
                        instance: string;
                        /** Request Id */
                        request_id: string;
                        /** Status */
                        status: number;
                        /** Title */
                        title: string;
                        /** Trace Id */
                        trace_id: string;
                        /**
                         * Type
                         * @default about:blank
                         */
                        type: string;
                    };
                };
            };
            /** @description A required dependency is unavailable. */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReadinessResponse"];
                };
            };
        };
    };
}
