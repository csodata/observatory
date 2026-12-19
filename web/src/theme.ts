import type { ResolvedTheme, ThemePreference } from "./types";

const STORAGE_KEY = "csodata-theme";
const listeners = new Set<(resolved: ResolvedTheme) => void>();
const mediaQuery =
  typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia("(prefers-color-scheme: light)")
    : null;

export function getThemePreference(): ThemePreference {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw === "light" || raw === "dark" || raw === "system") return raw;
  } catch {
    // Ignore storage access errors in restricted contexts
  }
  return "system";
}

export function resolveTheme(pref: ThemePreference = getThemePreference()): ResolvedTheme {
  if (pref === "light" || pref === "dark") return pref;
  return mediaQuery?.matches ? "light" : "dark";
}

export function applyTheme(pref: ThemePreference): ResolvedTheme {
  const root = document.documentElement;
  if (pref === "system") {
    root.removeAttribute("data-theme");
  } else {
    root.dataset.theme = pref;
  }
  try {
    localStorage.setItem(STORAGE_KEY, pref);
  } catch {
    // Ignore storage errors
  }
  const resolved = resolveTheme(pref);
  updateToggleButton(pref, resolved);
  listeners.forEach((cb) => cb(resolved));
  return resolved;
}

export function onThemeChange(cb: (resolved: ResolvedTheme) => void): () => void {
  listeners.add(cb);
  return () => listeners.delete(cb);
}

const NEXT_PREF: Record<ThemePreference, ThemePreference> = {
  system: "light",
  light: "dark",
  dark: "system",
};

const PREF_ICON: Record<ThemePreference, string> = {
  system: "◐",
  light: "☀",
  dark: "☾",
};

const PREF_LABEL: Record<ThemePreference, string> = {
  system: "Auto",
  light: "Light",
  dark: "Dark",
};

function updateToggleButton(pref: ThemePreference, resolved: ResolvedTheme): void {
  const btn = document.getElementById("theme-toggle");
  if (!btn) return;
  const icon = PREF_ICON[pref];
  const label = PREF_LABEL[pref];
  const next = NEXT_PREF[pref];
  btn.innerHTML = `<span class="theme-icon" aria-hidden="true">${icon}</span><span>${label}</span>`;
  const detail = pref === "system" ? `Auto (${resolved})` : label;
  btn.setAttribute("aria-label", `Theme: ${detail}. Click to switch to ${PREF_LABEL[next]}.`);
  btn.title = `Theme: ${detail} — click to switch to ${PREF_LABEL[next]}`;
}

export function initTheme(): ResolvedTheme {
  const pref = getThemePreference();
  const resolved = applyTheme(pref);

  mediaQuery?.addEventListener("change", () => {
    if (getThemePreference() === "system") {
      const nextResolved = resolveTheme("system");
      updateToggleButton("system", nextResolved);
      listeners.forEach((cb) => cb(nextResolved));
    }
  });

  document.getElementById("theme-toggle")?.addEventListener("click", () => {
    const current = getThemePreference();
    applyTheme(NEXT_PREF[current]);
  });

  return resolved;
}
