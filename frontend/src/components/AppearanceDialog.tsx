import type { ReactNode } from "react";
import { Check, Monitor, Moon, Palette, RotateCcw, Sun } from "lucide-react";
import { Button, Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";
import { PALETTES, useTheme, type ThemeSettings } from "@/lib/theme";
import { setDebug, useDebug } from "@/lib/debug";

function Group({ legend, children }: { legend: string; children: ReactNode }) {
  return (
    <fieldset className="mt-5">
      <legend className="mb-2 text-sm font-medium text-heading">{legend}</legend>
      {children}
    </fieldset>
  );
}

function Choice<T extends string>({ value, current, onPick, children, label }: { value: T; current: T; onPick: (v: T) => void; children: ReactNode; label?: string }) {
  const on = value === current;
  return (
    <button
      type="button"
      role="radio"
      aria-checked={on}
      aria-label={label}
      onClick={() => onPick(value)}
      className={cn(
        "flex flex-1 items-center justify-center gap-1.5 rounded-md border px-3 py-2 text-sm font-medium cursor-pointer",
        on ? "border-primary bg-primary text-white" : "border-line bg-surface text-ink hover:bg-tint",
      )}
    >
      {children}
    </button>
  );
}

function Segmented<K extends keyof ThemeSettings>({ field, options }: { field: K; options: { value: ThemeSettings[K]; label: string; icon?: ReactNode }[] }) {
  const { theme, update } = useTheme();
  return (
    <div role="radiogroup" className="flex gap-2">
      {options.map((o) => (
        <Choice key={o.value as string} value={o.value as string} current={theme[field] as string} onPick={(v) => update({ [field]: v } as Partial<ThemeSettings>)}>
          {o.icon}
          {o.label}
        </Choice>
      ))}
    </div>
  );
}

export function AppearanceDialog() {
  const { theme, update, reset } = useTheme();
  const debug = useDebug();
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button variant="outline" size="sm" aria-label="Customize appearance">
          <Palette className="h-4 w-4" /> <span className="hidden sm:inline">Appearance</span>
        </Button>
      </DialogTrigger>
      <DialogContent className="max-w-lg">
        <DialogTitle className="pr-6 text-xl font-semibold text-heading">Appearance</DialogTitle>
        <DialogDescription className="mt-1 text-sm text-muted">Changes apply instantly and are saved in this browser only.</DialogDescription>

        <Group legend="Colour palette">
          <div role="radiogroup" aria-label="Colour palette" className="grid grid-cols-2 gap-2 sm:grid-cols-3">
            {PALETTES.map((p) => {
              const on = theme.palette === p.id;
              return (
                <button
                  key={p.id}
                  type="button"
                  role="radio"
                  aria-checked={on}
                  aria-label={`${p.name}: ${p.note}`}
                  onClick={() => update({ palette: p.id })}
                  className={cn("relative rounded-lg border p-2.5 text-left cursor-pointer", on ? "border-primary ring-2 ring-accent/40" : "border-line hover:bg-tint")}
                >
                  <span className="mb-2 flex h-7 overflow-hidden rounded-md" aria-hidden>
                    {p.swatch.map((c) => <span key={c} className="flex-1" style={{ background: c }} />)}
                  </span>
                  <span className="block text-sm font-medium text-heading">{p.name}</span>
                  <span className="block text-xs text-muted">{p.note}</span>
                  {on && <Check className="absolute right-2 top-2 h-4 w-4 rounded-full bg-primary p-0.5 text-white" aria-hidden />}
                </button>
              );
            })}
          </div>
        </Group>

        <Group legend="Mode">
          <Segmented field="mode" options={[
            { value: "light", label: "Light", icon: <Sun className="h-4 w-4" /> },
            { value: "dark", label: "Dark", icon: <Moon className="h-4 w-4" /> },
            { value: "system", label: "System", icon: <Monitor className="h-4 w-4" /> },
          ]} />
        </Group>
        <Group legend="Size and spacing">
          <Segmented field="density" options={[{ value: "compact", label: "Compact" }, { value: "comfortable", label: "Comfortable" }, { value: "spacious", label: "Large" }]} />
        </Group>
        <Group legend="Corners">
          <Segmented field="corners" options={[{ value: "sharp", label: "Sharp" }, { value: "soft", label: "Soft" }, { value: "round", label: "Round" }]} />
        </Group>
        <Group legend="Heading font">
          <Segmented field="headingFont" options={[{ value: "classic", label: "Classic serif" }, { value: "modern", label: "Modern sans" }]} />
        </Group>

        <Group legend="Developer">
          <label className="flex cursor-pointer items-start gap-3 text-sm text-ink">
            <input type="checkbox" role="switch" checked={debug} onChange={(e) => setDebug(e.target.checked)} className="mt-1 h-4 w-4 accent-[var(--accent)]" />
            <span>
              Show technical details under answers
              <span className="block text-xs text-muted">Status codes, timings and the evidence map. Off for normal users.</span>
            </span>
          </label>
        </Group>

        <div className="mt-6 flex justify-end">
          <Button variant="outline" size="sm" onClick={reset}><RotateCcw className="h-4 w-4" /> Reset to default</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
