"use client";

import "leaflet/dist/leaflet.css";

import L from "leaflet";
import { useEffect, useRef, useState } from "react";

import { olaLayer } from "@/shared/map/olaLayer";
import { olaTileUrl, type OlaStyle } from "@/shared/map/olaTiles";

export interface PreviewPoint {
  n: number; // its number in the stop chain (1 = start), kept when an earlier place can't be found
  label: string;
  lat: number;
  lon: number;
}

const LAYERS: { key: string; label: string; style?: OlaStyle; note?: string }[] = [
  { key: "terrain", label: "Terrain", style: "default-earth-standard" },
  { key: "map", label: "Map", style: "default-dark-standard-low-poi" },
  { key: "satellite", label: "Satellite", note: "Ola Maps has no satellite imagery on its free tiles" },
];
const INDIA: L.LatLngTuple = [22.6, 80.5];

/**
 * The planner's live map: numbered stops joined in visiting order, redrawn as places are typed.
 * Leaflet is driven from effects (no react-leaflet): one effect owns the map, another redraws the route.
 */
export default function RoutePreview({ points }: { points: PreviewPoint[] }) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const tiles = useRef<L.TileLayer | null>(null);
  const route = useRef<L.LayerGroup | null>(null);
  const [layer, setLayer] = useState("map");
  const fit = useRef<() => void>(() => {});

  useEffect(() => {
    if (!el.current) return;
    // Whole zoom levels only: fractional zoom scales tiles and leaves hairline seams between them.
    // No fade/zoom animations: tiles that load while the tab is in the background could stay invisible.
    const m = L.map(el.current, {
      zoomControl: true, scrollWheelZoom: false, attributionControl: true,
      fadeAnimation: false, zoomAnimation: false, markerZoomAnimation: false,
    }).setView(INDIA, 4);
    m.attributionControl.setPrefix("");
    tiles.current = olaLayer("default-dark-standard-low-poi").addTo(m);
    route.current = L.layerGroup().addTo(m);
    map.current = m;
    // The card's size settles after layout (fonts, sticky column, window resize): re-measure, then re-fit the route.
    const ro = new ResizeObserver(() => {
      m.invalidateSize({ animate: false });
      fit.current();
    });
    ro.observe(el.current);
    return () => {
      ro.disconnect();
      m.remove();
      map.current = tiles.current = route.current = null;
    };
  }, []);

  useEffect(() => {
    const style = LAYERS.find((l) => l.key === layer)?.style;
    if (style) tiles.current?.setUrl(olaTileUrl(style));
  }, [layer]);

  useEffect(() => {
    const m = map.current;
    const g = route.current;
    if (!m || !g) return;
    g.clearLayers();
    const ll = points.map((p) => [p.lat, p.lon] as L.LatLngTuple);
    if (ll.length > 1) {
      L.polyline(ll, { color: "#F97316", weight: 3, opacity: 0.9, lineCap: "round", lineJoin: "round", smoothFactor: 1.5 }).addTo(g);
    }
    points.forEach((p) => {
      const icon = L.divIcon({ className: "mk", html: `<span>${p.n}</span>`, iconSize: [26, 26], iconAnchor: [13, 13] });
      L.marker([p.lat, p.lon], { icon, keyboard: false })
        .bindTooltip(p.label, { permanent: true, direction: "right", offset: [12, 0], className: "mk__label" })
        .addTo(g);
    });
    // No animation: places resolve one by one, and a running zoom animation swallows the next fit.
    fit.current = () => {
      if (ll.length === 1) m.setView(ll[0], 7, { animate: false });
      else if (ll.length > 1) m.fitBounds(L.latLngBounds(ll).pad(0.2), { maxZoom: 9, animate: false, paddingBottomRight: [0, 70] });
    };
    fit.current();
  }, [points]);

  return (
    <div className="preview__map">
      <div ref={el} className="preview__leaflet" role="region" aria-label="Map of your route" />
      <div className="layers" role="radiogroup" aria-label="Map style">
        {LAYERS.map((l) => (
          <button
            key={l.key}
            type="button"
            role="radio"
            aria-checked={layer === l.key}
            className={layer === l.key ? "on" : ""}
            disabled={!l.style}
            title={l.note}
            onClick={() => setLayer(l.key)}
          >
            {l.label}
          </button>
        ))}
      </div>
    </div>
  );
}
