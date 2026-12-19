"use client";

import { useEffect, useState } from "react";

import type { Pace } from "@/shared/api/types";
import { clearDna, DNA_EVENT, hasDna, loadDna, updateDna, type TravelerDna } from "@/shared/lib/travelerDna";
import { Icon } from "@/shared/ui/Icon";

const PACES: [Pace, string][] = [["relaxed", "Slow"], ["moderate", "Balanced"], ["packed", "Full days"]];
const BUDGETS: [NonNullable<TravelerDna["budgetStyle"]>, string][] = [["shoestring", "Shoestring"], ["mid-range", "Mid-range"], ["comfort", "Comfort"]];
const STAYS = ["Homestays", "Hotels", "Hostels", "Camps"], ENERGY = ["Quiet and easy", "A bit of both", "Adventure"], RIDES = ["Trains first", "Flights when faster"], AVOID = ["Overnight buses", "Crowds", "Long drives"];
const has = (list: string[], v: string) => list.some((x) => x.toLowerCase() === v.toLowerCase());
const toggle = (list: string[], v: string) => (has(list, v) ? list.filter((x) => x.toLowerCase() !== v.toLowerCase()) : [v, ...list].slice(0, 8));

/** What this browser has learned about how someone travels. New journeys start from it; all of it can be changed. */
export function DnaView() {
  const [d, setD] = useState<TravelerDna | null>(null);
  useEffect(() => {
    const load = () => setD(loadDna());
    load();
    window.addEventListener(DNA_EVENT, load);
    window.addEventListener("storage", load);
    return () => {
      window.removeEventListener(DNA_EVENT, load);
      window.removeEventListener("storage", load);
    };
  }, []);
  const learned = d ? [...d.transitPreferences.filter((x) => !has(RIDES, x)).map((x) => ({ x, key: "transitPreferences" as const })), ...d.dislikes.filter((x) => !has(AVOID, x)).map((x) => ({ x, key: "dislikes" as const }))] : [];
  const one = (title: string, options: { label: string; on: boolean; pick: () => void }[]) => (
    <div className="a-card"><h3>{title}</h3><div className="a-row">{options.map((o) => <button key={o.label} type="button" className={`a-chip${o.on ? " on" : ""}`} aria-pressed={o.on} onClick={o.pick}>{o.label}</button>)}</div></div>
  );
  return (
    <div className="a-root a-wrap a-page" style={{ maxWidth: 980 }}>
      <header><h1>Traveler DNA</h1><p>What we’ve learned about how you travel. New journeys start from here. It stays on this device, and shared trips never show it.</p></header>
      {d && (
        <>
          <div className="a-dna">
            {one("Pace", PACES.map(([k, label]) => ({ label, on: d.preferredPace === k, pick: () => updateDna({ preferredPace: d.preferredPace === k ? undefined : k }) })))}
            {one("Where you sleep", STAYS.map((label) => ({ label, on: d.stayPreference === label, pick: () => updateDna({ stayPreference: d.stayPreference === label ? undefined : label }) })))}
            {one("Getting around", RIDES.map((label) => ({ label, on: has(d.transitPreferences, label), pick: () => updateDna({ transitPreferences: toggle(d.transitPreferences, label) }) })))}
            {one("Energy", ENERGY.map((label) => ({ label, on: d.energy === label, pick: () => updateDna({ energy: d.energy === label ? undefined : label }) })))}
            {one("Budget", BUDGETS.map(([k, label]) => ({ label, on: d.budgetStyle === k, pick: () => updateDna({ budgetStyle: d.budgetStyle === k ? undefined : k }) })))}
            {one("Rather avoid", AVOID.map((label) => ({ label, on: has(d.dislikes, label), pick: () => updateDna({ dislikes: toggle(d.dislikes, label) }) })))}
          </div>
          {(d.homeCity || learned.length > 0) && (
            <div className="a-card" style={{ marginTop: 16, padding: "22px 24px" }}>
              <h3 style={{ marginBottom: 12 }}>Picked up from your trips and chats</h3>
              <div className="a-row">
                {d.homeCity && <button type="button" className="a-chip" aria-label={`Forget home city ${d.homeCity}`} onClick={() => updateDna({ homeCity: undefined })}>From {d.homeCity} <Icon name="close" size={12} /></button>}
                {learned.map(({ x, key }) => <button key={key + x} type="button" className="a-chip" aria-label={`Forget ${x}`} onClick={() => updateDna({ [key]: d[key].filter((y) => y !== x) })}>{key === "dislikes" ? `Avoids ${x}` : x} <Icon name="close" size={12} /></button>)}
              </div>
            </div>
          )}
          <button type="button" className="a-btn" style={{ marginTop: 24 }} disabled={!hasDna(d)} onClick={clearDna}>Clear saved preferences</button>
        </>
      )}
    </div>
  );
}
