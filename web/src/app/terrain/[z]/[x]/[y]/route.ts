/** Elevation tiles (Terrarium PNG, AWS Open Data) from our own origin, so the browser may read their pixels, cached
 *  at the edge for good: mountains don't move. */
const SOURCE = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium";

export async function GET(_req: Request, { params }: { params: Promise<{ z: string; x: string; y: string }> }) {
  const { z, x, y } = await params;
  const [Z, X, Y] = [z, x, y.replace(/\.png$/, "")].map((v) => (/^\d{1,5}$/.test(v) ? Number(v) : NaN));
  if (!(Z >= 3 && Z <= 12) || !(X < 2 ** Z) || !(Y < 2 ** Z)) return new Response("Not a tile", { status: 400 });
  try {
    const res = await fetch(`${SOURCE}/${Z}/${X}/${Y}.png`, { signal: AbortSignal.timeout(8000), cache: "no-store" });
    if (!res.ok) return new Response("Tile unavailable", { status: 502, headers: { "Cache-Control": "no-store" } });
    return new Response(await res.arrayBuffer(), {
      headers: { "Content-Type": "image/png", "Cache-Control": "public, max-age=31536000, s-maxage=31536000, immutable" },
    });
  } catch {
    return new Response("Tile unavailable", { status: 502, headers: { "Cache-Control": "no-store" } });
  }
}
