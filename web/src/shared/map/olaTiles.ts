import { API_BASE } from "@/shared/api/client";

/** Ola Maps raster styles the API proxies (it holds the key and caches tiles; see backend/app/tiles.py). */
export type OlaStyle =
  | "default-dark-standard" | "default-light-standard" | "default-dark-standard-low-poi"
  | "default-light-standard-low-poi" | "default-earth-standard";

export const olaTileUrl = (style: OlaStyle) => `${API_BASE}/api/map/tiles/${style}/{z}/{x}/{y}.png`;

/** Ola's maps are built on OpenStreetMap data, whose licence requires the OSM credit alongside Ola's. */
export const OLA_ATTRIBUTION =
  '&copy; <a href="https://maps.olakrutrim.com" target="_blank" rel="noopener">Ola Maps</a> · ' +
  '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>';
