import type { Metadata } from "next";

import { AtlasView } from "@/features/atlas/components/AtlasView";
import { generateMetadata as tripMetadata } from "../page";

export async function generateMetadata(props: { params: Promise<{ slug: string }> }): Promise<Metadata> {
  return tripMetadata(props);
}

export default async function AtlasPage({ params }: { params: Promise<{ slug: string }> }) {
  return <AtlasView slug={(await params).slug} />;
}
