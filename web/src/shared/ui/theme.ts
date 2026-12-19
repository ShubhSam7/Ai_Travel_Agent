"use client";

import { useEffect, useState } from "react";

/** Alpine Night (default) or Paper Topo, remembered in this browser. */
export type Theme = "dark" | "light";
const KEY = "tripplanner:theme", EVENT = "tripplanner:theme";

/** Runs in <head> before the first paint, so a saved light theme never flashes dark. */
export const THEME_SCRIPT = `try{if(JSON.parse(localStorage.getItem("${KEY}"))==="light")document.documentElement.dataset.theme="light"}catch(e){}`;

const current = (): Theme => (document.documentElement.dataset.theme === "light" ? "light" : "dark");

export function setTheme(t: Theme) {
  document.documentElement.dataset.theme = t;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", t === "light" ? "#F6F8FB" : "#0B101B");
  try {
    localStorage.setItem(KEY, JSON.stringify(t));
  } catch {
    /* not remembered, still applied */
  }
  window.dispatchEvent(new Event(EVENT));
}

export function useTheme(): Theme {
  const [theme, set] = useState<Theme>("dark"); // the server can't know: corrected right after mount
  useEffect(() => {
    const read = () => set(current());
    const other = (e: StorageEvent) => { if (e.key === KEY) setTheme(e.newValue === '"light"' ? "light" : "dark"); };
    read();
    window.addEventListener(EVENT, read);
    window.addEventListener("storage", other);
    return () => {
      window.removeEventListener(EVENT, read);
      window.removeEventListener("storage", other);
    };
  }, []);
  return theme;
}
