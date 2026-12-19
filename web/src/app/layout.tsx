import type { Metadata, Viewport } from "next";

import { AppShell } from "@/shared/ui/AppShell";
import { THEME_SCRIPT } from "@/shared/ui/theme";

import "./fonts.css";
import "./globals.css";
import "./atlas.css";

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
    <html lang="en" suppressHydrationWarning>
      <head>
        <link rel="preload" href="/fonts/jakarta-400-latin.woff2" as="font" type="font/woff2" crossOrigin="anonymous" />
        <link rel="preload" href="/fonts/newsreader-500-latin.woff2" as="font" type="font/woff2" crossOrigin="anonymous" />
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body suppressHydrationWarning>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
