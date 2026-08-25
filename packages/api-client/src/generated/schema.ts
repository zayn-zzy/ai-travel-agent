// Generated from services/api/openapi.json. Do not edit by hand.

export interface paths {
    "/api/v1/jobs/{job_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Poll a planning job
         * @description Return state plus the newest event for refresh recovery.
         */
        get: operations["get_planning_job"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/jobs/{job_id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Cancel a planning job
         * @description Cancel queued work or request cooperative running cancellation.
         */
        post: operations["cancel_planning_job"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/jobs/{job_id}/events": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Stream planning job progress
         * @description Replay persisted events then poll in short independent transactions.
         */
        get: operations["stream_planning_job_events"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/plans/{plan_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get a plan aggregate
         * @description Return the current version and newest-job pointers.
         */
        get: operations["get_plan"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/plans/{plan_id}/versions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List immutable plan versions
         * @description Return a newest-first page of owner-visible versions.
         */
        get: operations["list_plan_versions"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/plans/{plan_id}/versions/{version_no}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get one immutable plan version
         * @description Return itinerary, cost, freshness, license, and citation details.
         */
        get: operations["get_plan_version"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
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
    "/api/v1/trips/{trip_id}/plans": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Start asynchronous planning
         * @description Confirm one draft and enqueue a durable owner-scoped job.
         */
        post: operations["start_initial_plan"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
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
         * CoordinatesResponse
         * @description WGS84 coordinates detached from an external provider DTO.
         */
        CoordinatesResponse: {
            /** Latitude */
            latitude: number;
            /** Longitude */
            longitude: number;
        };
        /**
         * CostItemResponse
         * @description One deterministic displayed cost line.
         */
        CostItemResponse: {
            /** Category */
            category: string;
            /** Confidence */
            confidence: string;
            /** Currency */
            currency: string;
            /** Day Id */
            day_id: string | null;
            /** Description */
            description: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Itinerary Item Id */
            itinerary_item_id: string | null;
            /** Lower Minor */
            lower_minor: number;
            /** Pricing Basis */
            pricing_basis: string;
            /** Quantity */
            quantity: number;
            /** Source Id */
            source_id: string | null;
            /** Upper Minor */
            upper_minor: number;
        };
        /**
         * ItineraryDayResponse
         * @description One destination-local day with ordered items.
         */
        ItineraryDayResponse: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Items */
            items: components["schemas"]["ItineraryItemResponse"][];
            /**
             * Local Date
             * Format: date
             */
            local_date: string;
            /** Notes */
            notes: string | null;
            /** Ordinal */
            ordinal: number;
            /** Theme */
            theme: string | null;
            /** Warnings */
            warnings: string[];
            weather: components["schemas"]["WeatherResponse"] | null;
        };
        /**
         * ItineraryItemKind
         * @description Small presentation-neutral itinerary taxonomy.
         * @enum {string}
         */
        ItineraryItemKind: "activity" | "meal" | "transport" | "rest" | "lodging";
        /**
         * ItineraryItemResponse
         * @description One immutable itinerary item including map-safe location data.
         */
        ItineraryItemResponse: {
            coordinates: components["schemas"]["CoordinatesResponse"] | null;
            /** Distance Meters */
            distance_meters: number | null;
            /** Duration Minutes */
            duration_minutes: number;
            /**
             * End At
             * Format: date-time
             */
            end_at: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            kind: components["schemas"]["ItineraryItemKind"];
            /** Locked */
            locked: boolean;
            /** Notes */
            notes: string | null;
            /** Place Id */
            place_id: string | null;
            /** Provider Place Id */
            provider_place_id: string | null;
            /** Provider Reference Id */
            provider_reference_id: string | null;
            /** Sequence */
            sequence: number;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
            status: components["schemas"]["ItineraryItemStatus"];
            /** Title */
            title: string;
            /** Transport Mode */
            transport_mode: string | null;
            /** Travel Minutes */
            travel_minutes: number | null;
        };
        /**
         * ItineraryItemStatus
         * @description Whether an item is ordinary or carries a recognizable warning.
         * @enum {string}
         */
        ItineraryItemStatus: "planned" | "degraded";
        /**
         * JobEventData
         * @description Sanitized and bounded optional event information.
         */
        JobEventData: {
            /** Attempt */
            attempt?: number | null;
            /** Code */
            code?: string | null;
            /**
             * Question Codes
             * @default []
             */
            question_codes: string[];
            /** Retry After Seconds */
            retry_after_seconds?: number | null;
            /** Version No */
            version_no?: number | null;
            /**
             * Warning Codes
             * @default []
             */
            warning_codes: string[];
        };
        /**
         * JobEventResponse
         * @description One persisted event; ``id`` is monotonic within its job.
         */
        JobEventResponse: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Id */
            id: number;
            payload: components["schemas"]["JobEventData"];
            /** Progress */
            progress: number;
            stage: components["schemas"]["PlanningJobStage"];
            status: components["schemas"]["PlanningJobStatus"];
            type: components["schemas"]["PlanningJobEventType"];
        };
        /**
         * JobResponse
         * @description Polling compensation for clients that cannot maintain SSE.
         */
        JobResponse: {
            /** Attempt Count */
            attempt_count: number;
            /** Cancel Requested */
            cancel_requested: boolean;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Error Code */
            error_code: string | null;
            /** Finished At */
            finished_at: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            latest_event: components["schemas"]["JobEventResponse"] | null;
            /** Latest Event Id */
            latest_event_id: number | null;
            /** Max Attempts */
            max_attempts: number;
            /**
             * Plan Id
             * Format: uuid
             */
            plan_id: string;
            /** Progress */
            progress: number;
            /**
             * Question Codes
             * @default []
             */
            question_codes: string[];
            stage: components["schemas"]["PlanningJobStage"];
            /** Started At */
            started_at: string | null;
            status: components["schemas"]["PlanningJobStatus"];
            type: components["schemas"]["PlanningJobType"];
        };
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
         * PlanBudgetStatus
         * @description Deterministically recomputed budget result shown to users.
         * @enum {string}
         */
        PlanBudgetStatus: "within" | "at_risk" | "over";
        /**
         * PlanningJobEventType
         * @description Stable SSE event names.
         * @enum {string}
         */
        PlanningJobEventType: "job.queued" | "job.started" | "job.stage_changed" | "job.progress" | "job.retry_scheduled" | "job.needs_input" | "job.completed" | "job.failed" | "job.cancelled";
        /**
         * PlanningJobStage
         * @description Monotonic, code-owned planning stages exposed through progress APIs.
         * @enum {string}
         */
        PlanningJobStage: "queued" | "requirements" | "research" | "compose" | "optimize" | "budget" | "critique" | "publish" | "complete";
        /**
         * PlanningJobStatus
         * @description Durable job states, including the explicit needs-input terminal state.
         * @enum {string}
         */
        PlanningJobStatus: "queued" | "running" | "needs_input" | "succeeded" | "failed" | "cancelled";
        /**
         * PlanningJobType
         * @description Bounded planning operations understood by the worker.
         * @enum {string}
         */
        PlanningJobType: "initial_plan" | "replan";
        /**
         * PlanResponse
         * @description Mutable aggregate pointer without embedding the potentially large graph.
         */
        PlanResponse: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Current Job Id */
            current_job_id: string | null;
            /** Current Version No */
            current_version_no: number | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            status: components["schemas"]["PlanStatus"];
            /**
             * Trip Id
             * Format: uuid
             */
            trip_id: string;
            /** Trip Revision */
            trip_revision: number;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
        };
        /**
         * PlanSourceResponse
         * @description Freshness, licensing policy, attribution, and bound facts.
         */
        PlanSourceResponse: {
            /** Attributions */
            attributions: components["schemas"]["SourceAttributionResponse"][];
            /**
             * Expires At
             * Format: date-time
             */
            expires_at: string;
            /** Facts */
            facts: components["schemas"]["SourceFactResponse"][];
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Provider Id */
            provider_id: string;
            /**
             * Retrieved At
             * Format: date-time
             */
            retrieved_at: string;
            /** Snapshot Hash */
            snapshot_hash: string | null;
            /** Source Url */
            source_url: string | null;
            /** Storage Policy */
            storage_policy: string;
        };
        /**
         * PlanStartResponse
         * @description Identifiers returned immediately after durable enqueue.
         */
        PlanStartResponse: {
            /** Events Url */
            events_url: string;
            /**
             * Job Id
             * Format: uuid
             */
            job_id: string;
            /**
             * Plan Id
             * Format: uuid
             */
            plan_id: string;
            /** Replayed */
            replayed: boolean;
            status: components["schemas"]["PlanningJobStatus"];
        };
        /**
         * PlanStatus
         * @description Lifecycle of a user-visible plan aggregate.
         * @enum {string}
         */
        PlanStatus: "queued" | "generating" | "needs_input" | "ready" | "failed" | "archived";
        /**
         * PlanValidationStatus
         * @description Publication-gate result stored with a version snapshot.
         * @enum {string}
         */
        PlanValidationStatus: "valid" | "degraded";
        /**
         * PlanVersionDetail
         * @description Complete published graph used by itinerary, budget, and map views.
         */
        PlanVersionDetail: {
            /** Assumptions */
            assumptions: string[];
            /** Based On Version Id */
            based_on_version_id: string | null;
            budget_status: components["schemas"]["PlanBudgetStatus"];
            /** Cost Items */
            cost_items: components["schemas"]["CostItemResponse"][];
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Currency */
            currency: string;
            /** Days */
            days: components["schemas"]["ItineraryDayResponse"][];
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Plan Id
             * Format: uuid
             */
            plan_id: string;
            /** Sources */
            sources: components["schemas"]["PlanSourceResponse"][];
            /** Summary */
            summary: string;
            /** Timezone */
            timezone: string;
            /** Total Cost Lower Minor */
            total_cost_lower_minor: number;
            /** Total Cost Upper Minor */
            total_cost_upper_minor: number;
            trigger: components["schemas"]["PlanVersionTrigger"];
            validation_status: components["schemas"]["PlanValidationStatus"];
            /** Version No */
            version_no: number;
            /** Warnings */
            warnings: string[];
        };
        /**
         * PlanVersionPage
         * @description Newest-first immutable version page.
         */
        PlanVersionPage: {
            /** Items */
            items: components["schemas"]["PlanVersionSummary"][];
            /** Next Cursor */
            next_cursor?: number | null;
        };
        /**
         * PlanVersionSummary
         * @description Small version-list row.
         */
        PlanVersionSummary: {
            budget_status: components["schemas"]["PlanBudgetStatus"];
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Currency */
            currency: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Summary */
            summary: string;
            /** Timezone */
            timezone: string;
            /** Total Cost Lower Minor */
            total_cost_lower_minor: number;
            /** Total Cost Upper Minor */
            total_cost_upper_minor: number;
            trigger: components["schemas"]["PlanVersionTrigger"];
            validation_status: components["schemas"]["PlanValidationStatus"];
            /** Version No */
            version_no: number;
        };
        /**
         * PlanVersionTrigger
         * @description Reason an immutable plan version was produced.
         * @enum {string}
         */
        PlanVersionTrigger: "initial" | "feedback" | "manual";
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
         * SourceAttributionResponse
         * @description Safe provider attribution metadata.
         */
        SourceAttributionResponse: {
            /** Text */
            text: string;
            /** Url */
            url?: string | null;
        };
        /**
         * SourceFactResponse
         * @description A version fact backed by one source.
         */
        SourceFactResponse: {
            /**
             * Entity Id
             * Format: uuid
             */
            entity_id: string;
            /** Entity Type */
            entity_type: string;
            /** Fact Kind */
            fact_kind: string;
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
        /**
         * WeatherResponse
         * @description Labeled weather fact or explicit unavailability.
         */
        WeatherResponse: {
            /** Condition */
            condition?: string | null;
            /** Kind */
            kind: string;
            /** Precipitation Millimeters */
            precipitation_millimeters?: number | null;
            /** Precipitation Probability Percent */
            precipitation_probability_percent?: number | null;
            /** Source Key */
            source_key?: string | null;
            /** Temperature Max Celsius */
            temperature_max_celsius?: number | null;
            /** Temperature Min Celsius */
            temperature_min_celsius?: number | null;
            /** Unavailable Reason */
            unavailable_reason?: string | null;
            /** Wind Speed Kph */
            wind_speed_kph?: number | null;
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
    get_planning_job: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                job_id: string;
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
                    "application/json": components["schemas"]["JobResponse"];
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
    cancel_planning_job: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                job_id: string;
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
                    "application/json": components["schemas"]["JobResponse"];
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
    stream_planning_job_events: {
        parameters: {
            query?: never;
            header?: {
                "Last-Event-ID"?: string | null;
            };
            path: {
                job_id: string;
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
            /** @description A resumable server-sent event stream. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "text/event-stream": unknown;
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
    get_plan: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                plan_id: string;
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
                    "application/json": components["schemas"]["PlanResponse"];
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
    list_plan_versions: {
        parameters: {
            query?: {
                cursor?: number | null;
                limit?: number;
            };
            header?: never;
            path: {
                plan_id: string;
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
                    "application/json": components["schemas"]["PlanVersionPage"];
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
    get_plan_version: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                plan_id: string;
                version_no: number;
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
                    "application/json": components["schemas"]["PlanVersionDetail"];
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
    start_initial_plan: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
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
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlanStartResponse"];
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
