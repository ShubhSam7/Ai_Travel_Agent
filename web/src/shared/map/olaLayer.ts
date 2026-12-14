import L from "leaflet";

import { OLA_ATTRIBUTION, olaTileUrl, type OlaStyle } from "./olaTiles";

const BLANK = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";

/** An Ola Maps tile layer that retries a failed tile once (Ola sometimes drops one when a view
 *  asks for many at once) and shows nothing, not a white square, if it still fails. */
export function olaLayer(style: OlaStyle): L.TileLayer {
  const layer = L.tileLayer(olaTileUrl(style), { attribution: OLA_ATTRIBUTION, maxZoom: 18, errorTileUrl: BLANK });
  layer.on("tileerror", (e: L.TileErrorEvent) => {
    const img = e.tile as HTMLImageElement & { _retried?: boolean };
    const src = img.dataset.src ?? img.src;
    if (img._retried || !src || src.startsWith("data:")) return;
    img._retried = true;
    setTimeout(() => { img.src = `${src}${src.includes("?") ? "&" : "?"}retry=1`; }, 1500);
  });
  layer.on("tileloadstart", (e: L.TileEvent) => {
    const img = e.tile as HTMLImageElement;
    img.dataset.src = img.src;
  });
  return layer;
}
