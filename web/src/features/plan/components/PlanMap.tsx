"use client";

import "leaflet/dist/leaflet.css";

import L from "leaflet";
import { useEffect, useRef } from "react";

import type { PlaceRef, StopPlan } from "@/shared/api/types";
import { olaLayer } from "@/shared/map/olaLayer";

/**
 * Leaflet driven directly from one effect: the effect owns the map's whole life (create → draw →
 * map.remove()). This survives React StrictMode's double-mount, Fast Refresh and the page swapping
 * from "planning…" to the finished plan, which crashed the react-leaflet version
 * ("Cannot read properties of undefined (reading 'appendChild')" from a TileLayer attaching to a
 * map that had already been torn down).
 */
export default function PlanMap({ origin, stops }: { origin?: PlaceRef; stops: StopPlan[] }) {
  const el = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const node = el.current;
    if (!node || !stops.length) return;

    const map = L.map(node, { scrollWheelZoom: false, attributionControl: true });
    // Ola Maps tiles through our API, which holds the key and caches them. The app is dark-only.
    olaLayer("default-light-standard").addTo(map);

    const pts: L.LatLngExpression[] = [];
    const dot = (lat: number, lon: number, color: string, radius: number, label: string, permanent = false) => {
      pts.push([lat, lon]);
      L.circleMarker([lat, lon], { color, radius, fillOpacity: 0.85, weight: 2 })
        .bindTooltip(label, { permanent, direction: "top" })
        .addTo(map);
    };

    for (const s of stops) {
      for (const a of s.activities) if (a.lat != null && a.lon != null) dot(a.lat, a.lon, a.season_ok ? "#2E6F5E" : "#A8A29E", 5, `${a.name} · ${a.category}`);
      for (const x of s.stays) if (x.lat != null && x.lon != null) dot(x.lat, x.lon, "#4A7FB5", 5, `🛏 ${x.name}`);
    }
    if (stops.length > 1) {
      L.polyline(stops.map((s) => [s.lat, s.lon] as L.LatLngTuple), { color: "#C85A32", weight: 3, dashArray: "6 8" }).addTo(map);
    }
    stops.forEach((s, i) => dot(s.lat, s.lon, "#C85A32", 9, `${stops.length > 1 ? `${i + 1}. ` : ""}${s.name.split(",")[0]}`, true));
    if (origin && stops.length === 1 && pts.length === 1) pts.push([origin.lat, origin.lon]);

    map.fitBounds(L.latLngBounds(pts).pad(0.08), { maxZoom: 14 });
    // The container can change size after layout (fonts, sticky nav): re-measure once it settles.
    const ro = new ResizeObserver(() => map.invalidateSize());
    ro.observe(node);

    return () => {
      ro.disconnect();
      map.remove(); // detaches every layer and listener; the div can be reused by the next mount
    };
  }, [origin, stops]);

  return <div ref={el} className="map" role="region" aria-label="Map of stops, stays and things to do" />;
}
