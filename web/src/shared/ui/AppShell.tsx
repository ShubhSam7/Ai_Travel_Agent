"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import { listTrips } from "@/shared/lib/myTrips";
import { Icon } from "./Icon";
import { Logo } from "./Logo";
import { ServerWake } from "./ServerWake";
import { setTheme, useTheme } from "./theme";

/** Where the atlas page puts its own buttons (Play tour, Reset view), next to the theme switch. */
export const CONTROLS_ID = "atlas-controls";

/** The trip "Atlas", "Itinerary" and "Budget" open: the one on screen, else the latest in this browser. */
function useCurrentTrip(path: string): string | null {
  const here = path.startsWith("/p/") ? path.split("/")[2] : null;
  const [latest, setLatest] = useState<string | null>(null);
  useEffect(() => {
    const read = () => setLatest(listTrips()[0]?.slug ?? null);
    read();
    window.addEventListener("tripplanner:trips", read);
    return () => window.removeEventListener("tripplanner:trips", read);
  }, []);
  return here ?? latest;
}

export function AppShell({ children }: { children: ReactNode }) {
  const path = usePathname(), trip = useCurrentTrip(path), theme = useTheme();
  const [open, setOpen] = useState(false);
  useEffect(() => setOpen(false), [path]);
  const atlas = path.endsWith("/atlas") || path === "/atlas";
  const nav = [
    { label: "Discover", href: "/", on: path === "/" || path === "/plan" },
    { label: "Atlas", href: trip ? `/p/${trip}/atlas` : "/atlas", on: atlas },
    { label: "Itinerary", href: trip ? `/p/${trip}` : "/itinerary", on: !atlas && (path.startsWith("/p/") || path === "/itinerary") },
    { label: "My Trips", href: "/trips", on: path === "/trips" },
    { label: "Saved Stays", href: "/stays", on: path === "/stays" },
    { label: "Budget", href: path.startsWith("/p/") && trip ? `/budget?trip=${trip}` : "/budget", on: path === "/budget" },
    { label: "Traveler DNA", href: "/dna", on: path === "/dna" },
  ];
  if (path.endsWith("/notes")) return <main>{children}</main>; // the printable notebook brings its own bar
  return (
    <>
      <header className="a-root a-top no-print">
        <div className={`a-brand a-glass${open ? " open" : ""}`}>
          <Link className="a-logo" href="/"><Logo />TripPlanner</Link>
          <nav aria-label="Main" id="main-nav">
            {nav.map((n) => <Link key={n.label} href={n.href} aria-current={n.on ? "page" : undefined}>{n.label}</Link>)}
          </nav>
          <button type="button" className="a-btn s a-menu a-quiet" aria-label="Menu" aria-expanded={open} aria-controls="main-nav" onClick={() => setOpen(!open)}>
            <Icon name={open ? "close" : "menu"} />
          </button>
        </div>
        <div className="a-ctrls a-glass">
          <div id={CONTROLS_ID} style={{ display: "contents" }} />
          <button type="button" onClick={() => setTheme(theme === "dark" ? "light" : "dark")} aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}>
            <Icon name={theme === "dark" ? "sun" : "moon"} />
          </button>
        </div>
      </header>
      <main>{children}</main>
      <div className="a-wake"><ServerWake /></div>
      {!atlas && (
        <footer className="a-foot2">
          Data: Ola Maps, OpenStreetMap, Open-Meteo, Wikivoyage, RailRadar, datameet railways. Photos: Wikimedia Commons. Prices are estimates; confirm before booking.
        </footer>
      )}
    </>
  );
}
