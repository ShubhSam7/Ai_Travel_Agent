"use client";

import { useEffect, useState } from "react";

/**
 * useState that survives leaving the page and coming back in the same tab (sessionStorage), so a
 * half-filled form isn't lost on "Try again" or the browser's Back button. The saved value is read
 * after mount, so the server render and the first browser render match. `ready` turns true once the
 * saved value (if any) is in place.
 */
export function useSessionState<T>(key: string, initial: T, revive: (saved: T) => T = (v) => v) {
  const [value, setValue] = useState<T>(initial);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    try {
      const raw = sessionStorage.getItem(key);
      if (raw) setValue(revive(JSON.parse(raw) as T));
    } catch {
      /* storage blocked or bad JSON: start fresh */
    }
    setReady(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  useEffect(() => {
    if (!ready) return; // the saved value isn't applied yet: writing now would overwrite it with `initial`
    try {
      sessionStorage.setItem(key, JSON.stringify(value));
    } catch {
      /* quota or private mode: keep working without saving */
    }
  }, [key, value, ready]);

  return [value, setValue, ready] as const;
}
