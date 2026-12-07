import type { Mode, SeasonVerdict, StayKind } from "@/shared/api/types";
import type { Tone } from "@/shared/ui/Badge";

export const MODE_ICON: Record<Mode, string> = { train: "🚆", flight: "✈️", bus: "🚌", cab: "🚕", ferry: "⛴️", walk: "🚶" };

export const STAY_LABEL: Record<StayKind, string> = {
  hotel: "Hotel", hostel: "Hostel", guest_house: "Guest house", homestay: "Homestay", apartment: "Apartment", camp: "Camp",
};

export const CATEGORY_ICON: Record<string, string> = {
  trek: "🥾", water: "🌊", nature: "🌿", sightseeing: "📸", culture: "🛕", adventure: "🪂", food: "🍛",
};

export function seasonTone(s: SeasonVerdict): Tone {
  return s.label === "Ideal" ? "good" : s.label === "Good" ? "accent" : s.label === "Mixed" ? "warn" : "bad";
}

export const BOOKING_LABEL: Record<string, string> = {
  airbnb: "Airbnb", booking: "Booking.com", google_hotels: "Google Hotels", hostels_search: "Hostels",
};
