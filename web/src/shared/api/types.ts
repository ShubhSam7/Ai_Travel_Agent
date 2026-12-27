// TypeScript mirror of backend/app/models.py — keep in sync when the Python models change.

export type Pace = "relaxed" | "moderate" | "packed";
export type Mode = "train" | "flight" | "bus" | "cab" | "ferry" | "walk";
export type StayKind = "hotel" | "hostel" | "guest_house" | "homestay" | "apartment" | "camp";

export interface StopRequest {
  place: string;
  nights?: number | null;
}

/** What the traveller asked for, as hard limits (backend TripBrief). They see it, and can remove any of it. */
export interface TripBrief {
  region: { name: string; states: string[] } | null;
  named_places: string[];
  days_min: number | null;
  days_max: number | null;
  month?: number | null; // "in January", when they named no day
  people: number | null;
  who: string;
  must_haves: string[];
  avoid: string[];
  said: Record<string, string>;
  open: boolean;
}

export interface TripRequest {
  origin: string;
  destination?: string | null;
  stops?: StopRequest[];
  start_date?: string | null;
  return_date?: string | null;
  days?: number | null;
  budget_inr?: number | null;
  travelers: number;
  interests: string[];
  pace: Pace;
  description?: string | null; // the user's own words, if they described the trip
  brief?: TripBrief | null;
  traveler_dna?: Record<string, unknown> | null; // saved preferences from this browser (shared/lib/travelerDna)
}

export interface CostBand {
  low_inr: number;
  high_inr: number;
}

export interface Leg {
  mode: Mode;
  from_place: string;
  to_place: string;
  depart?: string | null;
  duration_min?: number | null;
  cost: CostBand;
  operator?: string | null;
  booking_url?: string | null;
  notes?: string | null;
}

export interface RouteOption {
  label: string;
  legs: Leg[];
  group_cost?: CostBand | null;
  duration_min?: number; // door to door, waits included
  via?: string | null; // gateway city it changes at, when the direct train is poor
  note?: string | null;
}

export interface Activity {
  name: string;
  category: string;
  lat?: number | null;
  lon?: number | null;
  distance_km?: number | null;
  cost?: CostBand | null;
  season_ok: boolean;
  season_note?: string | null;
  source_url?: string | null;
}

export interface Stay {
  name: string;
  kind: StayKind;
  lat?: number | null;
  lon?: number | null;
  price_per_night?: CostBand | null;
  booking_url?: string | null;
  source: string;
  note?: string | null;
}

export interface Insight {
  type: "tip" | "warning" | "scam" | "hidden_gem" | "food" | "budget";
  place?: string | null;
  text: string;
  season?: string | null;
  source_url?: string | null;
  source?: "instagram" | "x" | "reddit" | "wikivoyage" | "web" | null;
  author?: string | null;
  engagement?: number | null;
  posted?: string | null;
}

export interface GroupTrip {
  title: string;
  operator: string;
  url: string;
  price_from_inr?: number | null;
  duration?: string | null;
  departs_from?: string | null;
  schedule?: string | null;
  fits_budget?: boolean | null;
  snippet?: string | null;
}

export interface MetroInfo {
  city: string;
  has_metro: boolean;
  systems: string[];
  lines: string[];
  stations: number;
  note?: string | null;
  source: string;
}

export interface WebFind {
  interest: string;
  title: string;
  url: string;
  snippet?: string | null;
  price_from_inr?: number | null;
}

export interface StopPlan {
  name: string;
  lat: number;
  lon: number;
  nights: number;
  arrive?: string | null;
  season?: SeasonVerdict | null;
  activities: Activity[];
  stays: Stay[];
  stay_pick?: string | null;
  insights: Insight[];
  web_finds: WebFind[];
  metro?: MetroInfo | null;
  guide_url?: string | null;
  booking_links: Record<string, string>;
}

export interface TravelLeg {
  from_name: string;
  to_name: string;
  date?: string | null;
  options: RouteOption[];
  chosen?: number;
}

export interface SeasonVerdict {
  place: string;
  month: number;
  score: number;
  label: "Ideal" | "Good" | "Mixed" | "Avoid";
  reasons: string[];
  avg_max_c?: number | null;
  avg_min_c?: number | null;
  avg_rain_mm?: number | null;
}

export interface DayPlan {
  day: number;
  date?: string | null;
  title: string;
  items: string[];
  stay?: string | null;
  est_cost_inr: number;
}

export interface TripPlan {
  request: TripRequest;
  destination: string;
  season?: SeasonVerdict | null;
  outbound: RouteOption[];
  inbound: RouteOption[];
  activities: Activity[];
  stays: Stay[];
  insights: Insight[];
  days: DayPlan[];
  total_cost?: CostBand | null;
  cost_breakdown: Record<string, CostBand>;
  warnings: string[];
  stops: StopPlan[];
  legs: TravelLeg[];
  group_trips: GroupTrip[];
  origin_metro?: MetroInfo | null;
  ai?: AiNotes | null;
  parent?: string | null;
  review?: PlanReview | null;
  ideas?: TripIdea[]; // what to try when it's over budget or can't be done; missing on older trips
  over_budget_inr?: number | null; // 0 = within it, null = no budget
}

export interface TripIdea {
  kind: string;
  text: string;
  ask?: string | null; // the chat message that tries it
}

export interface PlaceRef {
  name: string;
  lat: number;
  lon: number;
}

export interface PlanExtras {
  origin?: PlaceRef;
  dest?: PlaceRef;
  booking_links?: Record<string, string>;
  credits_remaining?: number | null;
  guide?: { title: string; url: string; license: string; sections: Record<string, string> } | null;
}

export type StepStatus = "running" | "done" | "warn" | "error";

export type AgentName = "brain" | "scout" | "transit" | "stays" | "critic";

export interface ProgressEvent {
  i: number;
  step: string;
  status: StepStatus;
  message: string;
  label?: string;
  t: number;
  /** Agent reasoning: step "__thought__" with type agent_thought / critic_check. Absent on plain progress. */
  type?: "progress" | "agent_thought" | "critic_check";
  agent?: AgentName;
  verdict?: "revise" | "approved" | "revised" | "blocked";
}

export interface ReviewIssue {
  kind: "dates" | "budget" | "fatigue" | "season" | "geo" | "stay" | string;
  severity: "critical" | "warning" | string;
  message: string;
  fixed: boolean;
}

export interface PlanReview {
  status: "approved" | "revised" | "blocked" | string;
  issues: ReviewIssue[];
  summary: string;
}

export interface PlanRecord {
  slug: string;
  status: "running" | "done" | "failed";
  error?: string | null;
  request: TripRequest;
  plan: TripPlan | null;
  extras: PlanExtras | null;
  events: ProgressEvent[];
  parent?: string | null;
}

// ---------------------------------------------------------------- LLM layer

export interface AiNotes {
  overview: string;
  day_notes: { day: number; note: string }[];
  top_tips: { text: string; source_url?: string | null }[];
  watch_outs: string[];
  savings: string[];
  language?: string | null;
}

export interface TripRequestDraft {
  origin?: string | null;
  stops?: StopRequest[];
  start_date?: string | null;
  return_date?: string | null;
  days?: number | null;
  budget_inr?: number | null;
  travelers?: number | null;
  interests?: string[];
  pace?: Pace | null;
}

export interface IntakeQuestion {
  field: string;
  text: string;
  options: string[];
}

export interface IntakeResult {
  brief?: TripBrief;
  request: TripRequestDraft;
  questions: IntakeQuestion[];
  reply: string;
  ready: boolean;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface RefinePatch {
  summary: string;
  request_changes: TripRequestDraft;
  remove_stops: string[];
  route_prefs?: { leg: "all" | "outbound" | "return"; mode?: string | null; via?: string | null; then?: string | null }[];
  day_overrides: { day: number; title?: string | null; items: string[] }[];
  clear?: "budget_inr"[];
}

export interface ChatEntry extends ChatMessage {
  proposal?: RefinePatch; // chats from before edits applied themselves
  applied?: RefinePatch;  // the change this answer made (a new version of the plan)
}
