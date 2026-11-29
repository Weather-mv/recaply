/** Light / dark theme, shared with the website: the choice is saved as localStorage "rc_theme"
 *  (no choice = follow the system setting). index.html applies it before the first paint. */
export type Theme = "light" | "dark";

const KEY = "rc_theme";

export function currentTheme(): Theme {
  return document.documentElement.classList.contains("dark") ? "dark" : "light";
}

export function applyTheme(t: Theme, save = true): void {
  const root = document.documentElement;
  root.classList.toggle("dark", t === "dark");
  root.dataset.theme = t;
  if (save) {
    try {
      localStorage.setItem(KEY, t);
    } catch {
      /* private window: the choice lasts until reload */
    }
  }
  window.dispatchEvent(new CustomEvent("themechange", { detail: t }));
}
