"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { Icon, type IconName } from "./Icon";
import { Logo } from "./Logo";
import { ServerWake } from "./ServerWake";

/** Sidebar on a plan page: jumps to its sections. Elsewhere only the screens that exist. */
const PLAN_SIDE: { label: string; icon: IconName; anchor: string }[] = [
  { label: "Overview", icon: "overview", anchor: "" },
  { label: "Routes", icon: "routes", anchor: "map" },
  { label: "Stays", icon: "stays", anchor: "stop-1" },
  { label: "Transports", icon: "transport", anchor: "travel" },
  { label: "Activities", icon: "activities", anchor: "itinerary" },
];
const APP_SIDE: { label: string; icon: IconName; href: string }[] = [
  { label: "Planner", icon: "overview", href: "/" },
  { label: "My Trips", icon: "routes", href: "/trips" },
  { label: "Stays", icon: "stays", href: "/stays" },
  { label: "Budget", icon: "budget", href: "/budget" },
];

/** "+ Create New Trip": forget the saved form and conversation (kept per tab in sessionStorage) and start fresh. */
function startNewTrip() {
  try {
    Object.keys(sessionStorage).filter((k) => k.startsWith("trip-")).forEach((k) => sessionStorage.removeItem(k));
  } catch {
    /* storage blocked: nothing saved anyway */
  }
  window.location.assign("/");
}

export function AppShell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const onPlan = path.startsWith("/p/");
  const slug = onPlan ? path.split("/")[2] : "";

  return (
    <div className="shell">
      <header className="topbar no-print">
        <Link href="/" className="brand" aria-label="TripPlanner home">
          <Logo size={30} title="" />
          <span className="brand__name">Trip<span className="brand__accent">Planner</span></span>
          <span className="pill pill--version">v2.0</span>
        </Link>
        <nav className="topnav" aria-label="Main">
          <Link href="/" className={`topnav__tab${path === "/" ? " topnav__tab--on" : ""}`} aria-current={path === "/" ? "page" : undefined}>Planner</Link>
          <Link href="/trips" className={`topnav__tab${path === "/trips" || onPlan ? " topnav__tab--on" : ""}`}
                aria-current={path === "/trips" ? "page" : undefined}>My Trips</Link>
          <Link href="/stays" className={`topnav__tab${path === "/stays" ? " topnav__tab--on" : ""}`}
                aria-current={path === "/stays" ? "page" : undefined}>Saved Stays</Link>
          <Link href={onPlan ? `/budget?trip=${slug}` : "/budget"} className={`topnav__tab${path === "/budget" ? " topnav__tab--on" : ""}`}
                aria-current={path === "/budget" ? "page" : undefined}>Budget</Link>
        </nav>
        <div className="topbar__right">
          <span className="pill pill--muted topbar__data">India · free open data</span>
          <button type="button" className="btn btn--primary btn--small topbar__new" onClick={startNewTrip}>
            <Icon name="plus" size={16} /> <span>Create New Trip</span>
          </button>
        </div>
      </header>

      <nav className="sidenav no-print" aria-label="Sections">
        {onPlan
          ? [
              ...PLAN_SIDE.map((s, i) => (
                <a key={s.label} href={`#${s.anchor}`} className={`sidenav__item${i === 0 ? " sidenav__item--on" : ""}`}>
                  <Icon name={s.icon} size={20} />
                  <span>{s.label}</span>
                </a>
              )),
              <Link key="Budget" href={`/budget?trip=${slug}`} className="sidenav__item">
                <Icon name="budget" size={20} />
                <span>Budget</span>
              </Link>,
            ]
          : APP_SIDE.map((s) => (
              <Link key={s.label} href={s.href} className={`sidenav__item${path === s.href ? " sidenav__item--on" : ""}`}
                    aria-current={path === s.href ? "page" : undefined}>
                <Icon name={s.icon} size={20} />
                <span>{s.label}</span>
              </Link>
            ))}
      </nav>

      <main className="workspace">
        <ServerWake />
        {children}
        <footer className="footer">
          Data: Ola Maps, OpenStreetMap, Open-Meteo, Wikivoyage, RailRadar, datameet railways. Prices are estimates — confirm before booking.
        </footer>
      </main>
    </div>
  );
}
