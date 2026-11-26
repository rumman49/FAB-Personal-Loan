import { useEffect, useState } from "react";

// Technical details (status codes, timings, evidence map) are for developers. Normal users never see them.
// Switch on with ?debug=1 in the address, or the "Show technical details" switch in Appearance. Stored per browser.
const KEY = "fab-assistant-debug-v1";
const EVENT = "fab-debug-changed";

export function readDebug(search = typeof location !== "undefined" ? location.search : ""): boolean {
  if (new URLSearchParams(search).get("debug") === "1") return true;
  try {
    return localStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

export function setDebug(on: boolean) {
  try {
    if (on) localStorage.setItem(KEY, "1");
    else localStorage.removeItem(KEY);
  } catch {
    /* storage blocked: the switch simply does not persist */
  }
  window.dispatchEvent(new Event(EVENT));
}

export function useDebug(): boolean {
  const [on, setOn] = useState(readDebug);
  useEffect(() => {
    const h = () => setOn(readDebug());
    window.addEventListener(EVENT, h);
    return () => window.removeEventListener(EVENT, h);
  }, []);
  return on;
}
