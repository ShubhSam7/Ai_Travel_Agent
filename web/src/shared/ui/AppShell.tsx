"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { Icon, type IconName } from "./Icon";
import { Logo } from "./Logo";

const TABS = ["Planner", "Explore", "My Trips", "Saved Stays", "Budget", "Community"] as const;

/** Sidebar items. On a plan page they jump to its sections; screens that don't exist yet say so. */
const SIDE: { label: string; icon: IconName; anchor?: string }[] = [
  { label: "Overview", icon: "overview", anchor: "" },
  { label: "Routes", icon: "routes", anchor: "map" },
  { label: "Stays", icon: "stays", anchor: "stop-1" },
  { label: "Transports", icon: "transport", anchor: "travel" },
  { label: "Activities", icon: "activities", anchor: "itinerary" },
  { label: "Budget", icon: "budget", anchor: "budget" },
  { label: "Analytics", icon: "analytics" },
  { label: "Settings", icon: "settings" },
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

function Avatar() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);
  return (
    <div className="avatar" ref={ref}>
      <button type="button" className="avatar__btn" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <span className="avatar__img" aria-hidden>G</span>
        <Icon name="chevron" size={14} />
        <span className="sr-only">Account menu</span>
      </button>
      {open && (
        <div className="avatar__menu" role="menu">
          <p className="avatar__who"><strong>Guest</strong><span>Accounts are coming soon</span></p>
          <button type="button" role="menuitem" onClick={startNewTrip}>Start a new trip</button>
        </div>
      )}
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const onPlan = path.startsWith("/p/");

  return (
    <div className="shell">
      <header className="topbar no-print">
        <Link href="/" className="brand" aria-label="TripPlanner home">
          <Logo size={30} title="" />
          <span className="brand__name">Trip<span className="brand__accent">Planner</span></span>
          <span className="pill pill--version">v2.0</span>
        </Link>
        <nav className="topnav" aria-label="Main">
          {TABS.map((t) =>
            t === "Planner" ? (
              <Link key={t} href="/" className="topnav__tab topnav__tab--on" aria-current="page">{t}</Link>
            ) : (
              <span key={t} className="topnav__tab" aria-disabled="true" title="Coming soon">{t}</span>
            ),
          )}
        </nav>
        <div className="topbar__right">
          <span className="pill pill--muted topbar__data">India · free open data</span>
          <button type="button" className="icon-btn icon-btn--ghost topbar__bell" aria-label="Notifications (none yet)" title="No notifications yet">
            <Icon name="bell" />
          </button>
          <Avatar />
          <button type="button" className="btn btn--primary btn--small topbar__new" onClick={startNewTrip}>
            <Icon name="plus" size={16} /> <span>Create New Trip</span>
          </button>
        </div>
      </header>

      <nav className="sidenav no-print" aria-label="Sections">
        {SIDE.map((s) => {
          const active = s.label === "Overview";
          const live = s.anchor !== undefined && (onPlan || s.anchor === "");
          const cls = `sidenav__item${active ? " sidenav__item--on" : ""}`;
          return live ? (
            <a key={s.label} href={s.anchor ? `#${s.anchor}` : onPlan ? "#" : "/"} className={cls} aria-current={active ? "page" : undefined}>
              <Icon name={s.icon} size={20} />
              <span>{s.label}</span>
            </a>
          ) : (
            <span key={s.label} className={`${cls} sidenav__item--off`} aria-disabled="true" title={onPlan ? "Coming soon" : "Opens with a planned trip"}>
              <Icon name={s.icon} size={20} />
              <span>{s.label}</span>
            </span>
          );
        })}
      </nav>

      <main className="workspace">
        {children}
        <footer className="footer">
          Data: Ola Maps, OpenStreetMap, Open-Meteo, Wikivoyage, RailRadar, datameet railways. Prices are estimates — confirm before booking.
        </footer>
      </main>
    </div>
  );
}
