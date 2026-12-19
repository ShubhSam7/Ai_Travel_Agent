import type { Metadata, Viewport } from "next";
import { Newsreader, Plus_Jakarta_Sans } from "next/font/google";

import { AppShell } from "@/shared/ui/AppShell";
import { THEME_SCRIPT } from "@/shared/ui/theme";

import "./globals.css";
import "./atlas.css";

// latin-ext carries the ₹ sign.
const jakarta = Plus_Jakarta_Sans({ subsets: ["latin", "latin-ext"], display: "swap", variable: "--font-sans", weight: ["400", "500", "600", "700"] });
// Editorial serif for page titles, places and day headings.
const newsreader = Newsreader({ subsets: ["latin", "latin-ext"], display: "swap", variable: "--font-serif", weight: ["400", "500"], style: ["normal", "italic"] });

// Absolute URLs for link previews: the production domain on Vercel, localhost in development.
const SITE = process.env.NEXT_PUBLIC_SITE_URL
  ?? (process.env.VERCEL_PROJECT_PRODUCTION_URL ? `https://${process.env.VERCEL_PROJECT_PRODUCTION_URL}` : "http://localhost:3005");

export const metadata: Metadata = {
  metadataBase: new URL(SITE),
  title: "TripPlanner",
  description: "An intelligent travel atlas of India: see your whole journey in 3D, with real routes, seasons and stays, and change it by asking.",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#0B101B", viewportFit: "cover" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // suppressHydrationWarning only affects these two elements' own attributes: browser extensions
    // (Grammarly, ColorZilla, password managers, dark-mode tools) add attributes here before React hydrates.
    <html lang="en" className={`${jakarta.variable} ${newsreader.variable}`} suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} /></head>
      <body suppressHydrationWarning>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
