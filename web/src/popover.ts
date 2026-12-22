import { escapeHtml } from "./format";
import { GLOSSARY, type GlossaryEntry, type GlossaryKey } from "./glossary";

const dynamicEntries = new Map<string, Partial<GlossaryEntry>>();
let dynamicSeq = 0;

let popoverEl: HTMLDivElement | null = null;
let activeTrigger: HTMLElement | null = null;
let jumpHandler: ((anchorId: string) => void) | null = null;

export function clearDynamicGlossary(): void {
  dynamicEntries.clear();
}

export function explainBtn(key: GlossaryKey, overrides?: Partial<GlossaryEntry>): string {
  const base = GLOSSARY[key];
  let dynAttr = "";
  if (overrides) {
    const id = `d${++dynamicSeq}`;
    dynamicEntries.set(id, overrides);
    dynAttr = ` data-explain-dyn="${id}"`;
  }
  return `<button type="button" class="explain-btn" data-explain-key="${key}"${dynAttr} aria-haspopup="dialog" aria-expanded="false" aria-label="Explain ${escapeHtml(base.title)}" title="Explain ${escapeHtml(base.title)}">i</button>`;
}

function ensurePopover(): HTMLDivElement {
  if (popoverEl) return popoverEl;
  const el = document.createElement("div");
  el.id = "explain-popover";
  el.className = "popover hidden";
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-modal", "false");
  document.body.appendChild(el);
  popoverEl = el;
  return el;
}

export function closePopover(restoreFocus = false): void {
  if (!popoverEl || popoverEl.classList.contains("hidden")) return;
  popoverEl.classList.add("hidden");
  if (activeTrigger) {
    activeTrigger.setAttribute("aria-expanded", "false");
    if (restoreFocus) activeTrigger.focus();
    activeTrigger = null;
  }
}

function positionPopover(el: HTMLDivElement, trigger: HTMLElement): void {
  el.style.left = "12px";
  el.style.top = "12px";
  el.classList.remove("hidden");

  const rect = trigger.getBoundingClientRect();
  const popRect = el.getBoundingClientRect();
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const margin = 12;

  let top = rect.bottom + 8;
  if (top + popRect.height > vh - margin) {
    const above = rect.top - popRect.height - 8;
    top = above >= margin ? above : Math.max(margin, vh - popRect.height - margin);
  }

  let left = rect.left + rect.width / 2 - popRect.width / 2;
  left = Math.max(margin, Math.min(left, vw - popRect.width - margin));

  el.style.top = `${Math.round(top)}px`;
  el.style.left = `${Math.round(left)}px`;
}

export function openCustomPopover(
  trigger: HTMLElement,
  title: string,
  bodyHtml: string
): void {
  const el = ensurePopover();
  if (activeTrigger === trigger && !el.classList.contains("hidden")) {
    closePopover(false);
    return;
  }
  if (activeTrigger) {
    activeTrigger.setAttribute("aria-expanded", "false");
  }
  activeTrigger = trigger;
  trigger.setAttribute("aria-expanded", "true");

  el.setAttribute("aria-label", title);
  el.innerHTML = `
    <div class="popover-head">
      <strong>${escapeHtml(title)}</strong>
      <button type="button" class="popover-close" aria-label="Close explanation">&times;</button>
    </div>
    <div class="popover-body">${bodyHtml}</div>
  `;
  positionPopover(el, trigger);
}

function openGlossaryPopover(trigger: HTMLElement, key: GlossaryKey, dynId?: string): void {
  const base = GLOSSARY[key];
  const overrides = dynId ? dynamicEntries.get(dynId) : undefined;
  const entry: GlossaryEntry = { ...base, ...overrides };

  const caveatHtml = entry.caveat
    ? `<p class="popover-caveat"><strong>Note:</strong> ${escapeHtml(entry.caveat)}</p>`
    : "";
  const methodHtml = entry.methodAnchor
    ? `<div class="popover-foot"><button type="button" class="popover-link" data-method-anchor="${escapeHtml(entry.methodAnchor)}">Read methodology &rarr;</button></div>`
    : "";

  const bodyHtml = `
    <p class="popover-summary">${escapeHtml(entry.summary)}</p>
    <div class="popover-formula"><span>Rule / Denominator</span><code>${escapeHtml(entry.formula)}</code></div>
    ${caveatHtml}
    ${methodHtml}
  `;
  openCustomPopover(trigger, entry.title, bodyHtml);
}

export function initPopovers(onJumpToMethod: (anchorId: string) => void): void {
  jumpHandler = onJumpToMethod;

  document.addEventListener("click", (e) => {
    const target = e.target as HTMLElement | null;
    if (!target) return;

    const closeBtn = target.closest<HTMLElement>(".popover-close");
    if (closeBtn) {
      e.stopPropagation();
      closePopover(true);
      return;
    }

    const methodLink = target.closest<HTMLElement>(".popover-link[data-method-anchor]");
    if (methodLink) {
      const anchor = methodLink.dataset.methodAnchor;
      closePopover(false);
      if (anchor && jumpHandler) jumpHandler(anchor);
      return;
    }

    const btn = target.closest<HTMLElement>(".explain-btn[data-explain-key]");
    if (btn) {
      e.stopPropagation();
      e.preventDefault();
      const key = btn.dataset.explainKey as GlossaryKey;
      if (key && key in GLOSSARY) {
        openGlossaryPopover(btn, key, btn.dataset.explainDyn);
      }
      return;
    }

    if (popoverEl && !popoverEl.classList.contains("hidden")) {
      if (!popoverEl.contains(target) && target !== activeTrigger && !activeTrigger?.contains(target)) {
        closePopover(false);
      }
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && popoverEl && !popoverEl.classList.contains("hidden")) {
      // Escape closes one thing at a time: the explanation first, then what is under it.
      e.preventDefault();
      closePopover(true);
    }
  });

  window.addEventListener("resize", () => closePopover(false));
}
