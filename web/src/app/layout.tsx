import type { Metadata, Viewport } from "next";
import { Inter, Newsreader } from "next/font/google";

import { AppShell } from "@/shared/ui/AppShell";

import "./globals.css";

const inter = Inter({ subsets: ["latin"], display: "swap", variable: "--font-sans", weight: ["400", "500", "600"] });
// Editorial serif for page titles, places and day headings.
const newsreader = Newsreader({ subsets: ["latin"], display: "swap", variable: "--font-serif", weight: ["400", "500", "600"], style: ["normal", "italic"] });

// Absolute URLs for link previews: the production domain on Vercel, localhost in development.
const SITE = process.env.NEXT_PUBLIC_SITE_URL
  ?? (process.env.VERCEL_PROJECT_PRODUCTION_URL ? `https://${process.env.VERCEL_PROJECT_PRODUCTION_URL}` : "http://localhost:3005");

export const metadata: Metadata = {
  metadataBase: new URL(SITE),
  title: "TripPlanner",
  description: "Plan an India trip — routes, season, stays and things to do, on free open data.",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#F6F2EA" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // suppressHydrationWarning only affects these two elements' own attributes: browser extensions
    // (Grammarly, ColorZilla, password managers, dark-mode tools) add attributes here before React hydrates.
    <html lang="en" className={`${inter.variable} ${newsreader.variable}`} suppressHydrationWarning>
      <body suppressHydrationWarning>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
