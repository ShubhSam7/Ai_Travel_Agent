import { ImageResponse } from "next/og";

import { fetchPlanForPreview } from "@/shared/api/server";
import { shareSummary } from "@/shared/lib/shareSummary";

export const alt = "TripPlanner trip plan";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

/** Inter subset for exactly these characters (the default font has no ₹), or null if it can't be fetched. */
async function inter(weight: 400 | 700, text: string): Promise<ArrayBuffer | null> {
  try {
    const css = await (await fetch(`https://fonts.googleapis.com/css2?family=Inter:wght@${weight}&text=${encodeURIComponent(text)}`,
                                   { signal: AbortSignal.timeout(3000) })).text();
    const url = css.match(/src: url\((.+?)\) format\('(?:opentype|truetype)'\)/)?.[1];
    return url ? await (await fetch(url, { signal: AbortSignal.timeout(3000) })).arrayBuffer() : null;
  } catch {
    return null;
  }
}

/** The card WhatsApp, X and Slack show for a shared plan, in the app's navy and orange. */
export default async function Image({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const s = shareSummary(await fetchPlanForPreview(slug));
  const chars = `TripPlanner${s.route}${s.facts.join("")}Trains · flights · stays · day plan→`;
  const [regular, bold] = await Promise.all([inter(400, chars), inter(700, chars)]);
  if (!regular || !bold) s.facts = s.facts.map((f) => f.replace("₹", "Rs ")); // no ₹ glyph without Inter
  const fonts = regular && bold
    ? [{ name: "Inter", data: regular, weight: 400 as const }, { name: "Inter", data: bold, weight: 700 as const }]
    : undefined;
  const stops = s.route.split(" → ");
  return new ImageResponse(
    (
      <div style={{ width: "100%", height: "100%", display: "flex", flexDirection: "column", justifyContent: "space-between",
                    background: "#0A0E17", color: "#F1F5F9", padding: "64px 72px", fontFamily: fonts ? "Inter" : "sans-serif" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 18 }}>
          <div style={{ width: 56, height: 56, borderRadius: 14, background: "#F97316", display: "flex", alignItems: "center",
                        justifyContent: "center", fontSize: 34, color: "#fff", fontWeight: 700 }}>T</div>
          <div style={{ display: "flex", fontSize: 34, fontWeight: 700 }}>
            Trip<span style={{ color: "#F97316" }}>Planner</span>
          </div>
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 14, fontSize: stops.length > 4 ? 54 : 64,
                      fontWeight: 700, lineHeight: 1.15 }}>
          {stops.map((p, i) => (
            <div key={i} style={{ display: "flex", alignItems: "center", gap: 14 }}>
              {i > 0 && <span style={{ color: "#F97316" }}>→</span>}
              <span>{p}</span>
            </div>
          ))}
        </div>
        <div style={{ display: "flex", gap: 16 }}>
          {s.facts.map((f) => (
            <div key={f} style={{ display: "flex", padding: "12px 22px", borderRadius: 999, fontSize: 30,
                                  background: "rgba(249,115,22,0.14)", border: "2px solid rgba(249,115,22,0.45)", color: "#FDBA74" }}>
              {f}
            </div>
          ))}
          <div style={{ display: "flex", marginLeft: "auto", alignItems: "center", fontSize: 26, color: "#94A3B8" }}>
            Trains · flights · stays · day plan
          </div>
        </div>
      </div>
    ),
    { ...size, fonts },
  );
}
