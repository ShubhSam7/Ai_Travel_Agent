"use client";

import { useEffect, useState } from "react";

import { apiGet } from "@/shared/api/client";
import type { Photo } from "@/shared/lib/photoCredits";

const seen = new Map<string, Promise<Photo | null>>();

function find(place: string): Promise<Photo | null> {
  let p = seen.get(place);
  if (!p) {
    p = apiGet<{ photo: Photo | null }>(`/api/photos?place=${encodeURIComponent(place)}`, 0).then((r) => r.photo).catch(() => null);
    seen.set(place, p);
  }
  return p;
}

/** A real photo of a place, or null while looking and when there is none. */
export function usePhoto(place: string | null | undefined): Photo | null {
  const [photo, setPhoto] = useState<Photo | null>(null);
  useEffect(() => {
    let off = false;
    setPhoto(null);
    if (place) void find(place).then((p) => !off && setPhoto(p));
    return () => {
      off = true;
    };
  }, [place]);
  return photo;
}

export function Credit({ photo, prefix = "Photo: " }: { photo: Photo; prefix?: string }) {
  return <>{prefix}{photo.by}, <a href={photo.page} target="_blank" rel="noopener noreferrer">{photo.license}</a></>;
}

/** Contour lines: the stand-in wherever there is no photo. `seed` varies the pattern. */
export function Contours({ seed = 0 }: { seed?: number }) {
  const k = seed % 5;
  return (
    <svg className="a-topo" viewBox="0 0 400 150" preserveAspectRatio="none" aria-hidden>
      {[0, 1, 2, 3, 4, 5, 6].map((i) => (
        <path key={i} d={`M0 ${150 - i * 19} C ${60 + k * 22} ${120 - i * 26}, ${130 + k * 9} ${40 + i * 5}, ${205 - k * 12} ${72 - i * 13} S ${330 - k * 10} ${140 - i * 22}, 400 ${92 - i * 15}`} />
      ))}
    </svg>
  );
}

export function NoPhoto({ text, seed }: { text?: string; seed?: number }) {
  return <div className="a-noph"><Contours seed={seed} />{text && <span>{text}</span>}</div>;
}

/** Photo with its credit, or contour lines. */
export function PlaceFigure({ place, ratio = "4 / 3", seed, caption }: { place: string; ratio?: string; seed?: number; caption?: boolean }) {
  const photo = usePhoto(place);
  if (!photo) return <div style={{ aspectRatio: ratio, display: "grid" }}><div className="a-noph" style={{ height: "auto" }}><Contours seed={seed} /></div></div>;
  return (
    <>
      {/* eslint-disable-next-line @next/next/no-img-element -- already resized by Wikimedia */}
      <img className="a-photo" src={photo.src} alt={photo.title} style={{ aspectRatio: ratio }} loading="lazy" decoding="async" />
      {caption && <div className="a-cr" style={{ padding: "8px 16px" }}>{photo.title}. <Credit photo={photo} /></div>}
    </>
  );
}
