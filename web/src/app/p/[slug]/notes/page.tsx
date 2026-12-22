import type { Metadata } from "next";
import { Caveat, Kalam } from "next/font/google";

import { NotesView } from "@/features/trip-notes/components/NotesView";
import { generateMetadata as tripMetadata } from "../page";

import "@/features/trip-notes/notes.css";

// Handwriting, loaded only on this page. Kalam also writes Devanagari, for trips described in Hindi.
const kalam = Kalam({ weight: ["400", "700"], subsets: ["latin", "devanagari"], variable: "--font-kalam", display: "swap" });
const caveat = Caveat({ weight: ["700"], subsets: ["latin"], variable: "--font-caveat", display: "swap" });

type Props = { params: Promise<{ slug: string }>; searchParams: Promise<{ print?: string }> };

export async function generateMetadata(props: Props): Promise<Metadata> {
  const meta = await tripMetadata(props);
  return { ...meta, title: `Trip notes: ${String(meta.title ?? "").replace(/ · TripPlanner$/, "")}` };
}

export default async function NotesPage({ params, searchParams }: Props) {
  const [{ slug }, { print }] = await Promise.all([params, searchParams]);
  return <div className={`${kalam.variable} ${caveat.variable}`}><NotesView slug={slug} print={print === "1"} /></div>;
}
