"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { Icon, type IconName } from "./Icon";
import { Logo } from "./Logo";
import { ServerWake } from "./ServerWake";

/** The four screens; the top bar on desktop, the bottom bar on phones. Budget opens the trip being viewed. */
const NAV: { label: string; short: string; icon: IconName; href: string }[] = [
  { label: "Planner", short: "Planner", icon: "overview", href: "/" },
  { label: "My Trips", short: "Trips", icon: "routes", href: "/trips" },
  { label: "Saved Stays", short: "Stays", icon: "stays", href: "/stays" },
  { label: "Budget", short: "Budget", icon: "budget", href: "/budget" },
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
  const hrefFor = (href: string) => (href === "/budget" && onPlan ? `/budget?trip=${slug}` : href);

  return (
    <div className="shell">
      <header className="topbar no-print">
        <Link href="/" className="brand" aria-label="TripPlanner home">
          <Logo size={28} title="" />
          <span className="brand__name">TripPlanner</span>
          <span className="pill pill--version">India</span>
        </Link>
        <nav className="topnav" aria-label="Main">
          {NAV.map((n) => {
            const on = path === n.href || (n.href === "/trips" && onPlan);
            return (
              <Link key={n.href} href={hrefFor(n.href)} className={`topnav__tab${on ? " topnav__tab--on" : ""}`}
                    aria-current={path === n.href ? "page" : undefined}>{n.label}</Link>
            );
          })}
        </nav>
        <div className="topbar__right">
          <span className="pill topbar__data">India · open data</span>
          <button type="button" className="btn btn--primary btn--small topbar__new" onClick={startNewTrip}>
            <Icon name="plus" size={16} /> <span>New Trip</span>
          </button>
        </div>
      </header>

      <nav className="sidenav no-print" aria-label="Main">
        {NAV.map((n) => {
          const on = path === n.href || (n.href === "/trips" && onPlan);
          return (
            <Link key={n.href} href={hrefFor(n.href)} className={`sidenav__item${on ? " sidenav__item--on" : ""}`}
                  aria-current={path === n.href ? "page" : undefined}>
              <Icon name={n.icon} size={20} />
              <span>{n.short}</span>
            </Link>
          );
        })}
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
