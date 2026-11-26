import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export const PALETTES = [
  { id: "midnight", name: "FAB Midnight", note: "Deep navy, sky blue and gold (default)", swatch: ["#070d18", "#1f66a3", "#d4a64a"] },
  { id: "violet", name: "Studio Violet", note: "The Legal RAG Ver4 plum and violet", swatch: ["#0e0d13", "#7c3aed", "#c084fc"] },
  { id: "falcon", name: "Falcon", note: "Deep teal and brass", swatch: ["#0a3039", "#0f5560", "#c9962b"] },
  { id: "navy", name: "Classic Navy", note: "Traditional banking blue", swatch: ["#0b2a4a", "#1b4d80", "#c9a24a"] },
  { id: "desert", name: "Desert", note: "Terracotta and sand", swatch: ["#2e1c14", "#9a3f1d", "#d9a441"] },
  { id: "indigo", name: "Indigo", note: "Modern violet-blue", swatch: ["#17163f", "#3b3a9e", "#e0b341"] },
  { id: "emerald", name: "Emerald", note: "Calm green", swatch: ["#072c22", "#0b6b4d", "#d0a83a"] },
  { id: "graphite", name: "Graphite", note: "Neutral and quiet", swatch: ["#141a22", "#2f3a48", "#c58b3c"] },
] as const;

export type PaletteId = (typeof PALETTES)[number]["id"];
export type ModeChoice = "light" | "dark" | "system";
export type Density = "compact" | "comfortable" | "spacious";
export type Corners = "sharp" | "soft" | "round";
export type HeadingFont = "classic" | "modern";

export interface ThemeSettings {
  palette: PaletteId;
  mode: ModeChoice;
  density: Density;
  corners: Corners;
  headingFont: HeadingFont;
}

export const DEFAULT_THEME: ThemeSettings = { palette: "midnight", mode: "dark", density: "comfortable", corners: "soft", headingFont: "modern" };

const STORAGE_KEY = "fab-assistant-theme-v1";

const oneOf = <T extends string>(v: unknown, allowed: readonly T[], fallback: T): T => (allowed.includes(v as T) ? (v as T) : fallback);

/** Accepts anything (old, partial or corrupted storage) and returns valid settings. */
export function sanitizeTheme(raw: unknown): ThemeSettings {
  const o = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  return {
    palette: oneOf(o.palette, PALETTES.map((p) => p.id), DEFAULT_THEME.palette),
    mode: oneOf(o.mode, ["light", "dark", "system"] as const, DEFAULT_THEME.mode),
    density: oneOf(o.density, ["compact", "comfortable", "spacious"] as const, DEFAULT_THEME.density),
    corners: oneOf(o.corners, ["sharp", "soft", "round"] as const, DEFAULT_THEME.corners),
    headingFont: oneOf(o.headingFont, ["classic", "modern"] as const, DEFAULT_THEME.headingFont),
  };
}

export function loadTheme(search = typeof location !== "undefined" ? location.search : ""): ThemeSettings {
  let saved: unknown;
  try {
    saved = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "null");
  } catch {
    saved = undefined; // storage blocked or corrupted: use defaults
  }
  const base = sanitizeTheme(saved);
  // Optional one-off preview via the URL, e.g. ?palette=desert&mode=dark. Not saved.
  const q = new URLSearchParams(search);
  return sanitizeTheme({
    palette: q.get("palette") ?? base.palette,
    mode: q.get("mode") ?? base.mode,
    density: q.get("density") ?? base.density,
    corners: q.get("corners") ?? base.corners,
    headingFont: q.get("font") ?? base.headingFont,
  });
}

export const resolveMode = (mode: ModeChoice, systemDark: boolean): "light" | "dark" => (mode === "system" ? (systemDark ? "dark" : "light") : mode);

export function applyTheme(t: ThemeSettings, systemDark: boolean, el: HTMLElement = document.documentElement) {
  el.dataset.palette = t.palette;
  el.dataset.mode = resolveMode(t.mode, systemDark);
  el.dataset.density = t.density;
  el.dataset.radius = t.corners;
  el.dataset.font = t.headingFont;
}

interface Ctx {
  theme: ThemeSettings;
  update: (p: Partial<ThemeSettings>) => void;
  reset: () => void;
}
const ThemeContext = createContext<Ctx | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<ThemeSettings>(() => loadTheme());
  const [systemDark, setSystemDark] = useState(() => typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: dark)").matches);

  useEffect(() => {
    if (typeof matchMedia !== "function") return;
    const mq = matchMedia("(prefers-color-scheme: dark)");
    const on = (e: MediaQueryListEvent) => setSystemDark(e.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);

  useEffect(() => applyTheme(theme, systemDark), [theme, systemDark]);

  const value = useMemo<Ctx>(
    () => ({
      theme,
      update: (p) =>
        setTheme((cur) => {
          const next = sanitizeTheme({ ...cur, ...p });
          try {
            localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
          } catch {
            /* storage unavailable: the choice still applies for this visit */
          }
          return next;
        }),
      reset: () => {
        try {
          localStorage.removeItem(STORAGE_KEY);
        } catch {
          /* ignore */
        }
        setTheme(DEFAULT_THEME);
      },
    }),
    [theme],
  );
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): Ctx {
  const c = useContext(ThemeContext);
  if (!c) throw new Error("useTheme must be used inside ThemeProvider");
  return c;
}
