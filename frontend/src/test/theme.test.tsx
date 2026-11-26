import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { AppearanceDialog } from "@/components/AppearanceDialog";
import { applyTheme, DEFAULT_THEME, loadTheme, resolveMode, sanitizeTheme, ThemeProvider } from "@/lib/theme";

beforeEach(() => localStorage.clear());
afterEach(() => {
  localStorage.clear();
  delete document.documentElement.dataset.palette;
});

describe("theme settings", () => {
  it("rejects invalid or corrupted values and falls back to defaults", () => {
    expect(sanitizeTheme({ palette: "hotpink", mode: 5, density: "huge" })).toEqual(DEFAULT_THEME);
    expect(sanitizeTheme(null)).toEqual(DEFAULT_THEME);
    expect(sanitizeTheme({ palette: "desert" }).palette).toBe("desert");
  });
  it("survives broken storage", () => {
    localStorage.setItem("fab-assistant-theme-v1", "{not json");
    expect(loadTheme("")).toEqual(DEFAULT_THEME);
  });
  it("lets the URL preview a theme without saving it", () => {
    const t = loadTheme("?palette=indigo&mode=dark&font=modern");
    expect(t.palette).toBe("indigo");
    expect(t.mode).toBe("dark");
    expect(t.headingFont).toBe("modern");
    expect(localStorage.getItem("fab-assistant-theme-v1")).toBeNull();
  });
  it("resolves system mode from the OS setting", () => {
    expect(resolveMode("system", true)).toBe("dark");
    expect(resolveMode("system", false)).toBe("light");
    expect(resolveMode("light", true)).toBe("light");
  });
  it("applies data attributes to the page", () => {
    const el = document.createElement("div");
    applyTheme({ ...DEFAULT_THEME, palette: "emerald", mode: "dark", density: "compact", corners: "sharp" }, false, el);
    expect(el.dataset).toMatchObject({ palette: "emerald", mode: "dark", density: "compact", radius: "sharp" });
  });
});

describe("Appearance dialog", () => {
  it("changes the palette and mode, saves them, and can reset", async () => {
    render(<ThemeProvider><AppearanceDialog /></ThemeProvider>);
    await userEvent.click(screen.getByRole("button", { name: "Customize appearance" }));
    await userEvent.click(screen.getByRole("radio", { name: /Desert/ }));
    await userEvent.click(screen.getByRole("radio", { name: "Dark" }));
    expect(document.documentElement.dataset.palette).toBe("desert");
    expect(document.documentElement.dataset.mode).toBe("dark");
    expect(JSON.parse(localStorage.getItem("fab-assistant-theme-v1")!)).toMatchObject({ palette: "desert", mode: "dark" });
    await userEvent.click(screen.getByRole("button", { name: /Reset to default/ }));
    expect(document.documentElement.dataset.palette).toBe("midnight");
    expect(localStorage.getItem("fab-assistant-theme-v1")).toBeNull();
  });
});
