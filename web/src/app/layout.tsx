import type { Metadata, Viewport } from "next";
import Link from "next/link";

import { Logo } from "@/shared/ui/Logo";

import "./globals.css";

export const metadata: Metadata = {
  title: "Trip Planner",
  description: "Plan an India trip — routes, season, stays and things to do, on free open data.",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // suppressHydrationWarning only affects these two elements' own attributes: browser extensions
    // (Grammarly, ColorZilla, password managers, dark-mode tools) add attributes here before React hydrates.
    <html lang="en" suppressHydrationWarning>
      <body suppressHydrationWarning>
        <header className="topbar no-print">
          <Link href="/" className="brand" aria-label="Trip Planner home">
            <Logo size={30} title="" />
            <span className="brand__name">
              Trip<span className="brand__accent">Planner</span>
            </span>
          </Link>
          <span className="muted small">India · free open data</span>
        </header>
        <main className="container">{children}</main>
        <footer className="footer muted small">
          Data: OpenStreetMap, Open-Meteo, Wikivoyage, datameet railways. Prices are estimates — confirm before booking.
        </footer>
      </body>
    </html>
  );
}
