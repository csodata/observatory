import { escapeHtml } from "./format";
import type { GlossaryKey } from "./glossary";
import { explainBtn } from "./popover";

export interface TableColumn<T> {
  key: string;
  label: string;
  align?: "left" | "right";
  /** Extra class for the column's cells, such as "wide-only". */
  cls?: string;
  explainKey?: GlossaryKey;
  sortValue?: (row: T) => number | string;
  render: (row: T) => string;
}

export interface SortableTableOptions<T> {
  columns: Array<TableColumn<T>>;
  rows: T[];
  initialSort?: { key: string; dir: "asc" | "desc" };
  onRowClick?: (row: T, index: number) => void;
  onRowHover?: (row: T | null) => void;
  isRowActive?: (row: T) => boolean;
  rowTitle?: (row: T) => string;
  emptyMessage?: string;
  /** Show only the first rows, in the current sort order, until the reader asks for the rest. */
  limit?: number;
  limitNoun?: string;
}

export function renderSortableTable<T>(
  container: HTMLElement,
  opts: SortableTableOptions<T>
): void {
  let sortKey = opts.initialSort?.key ?? null;
  let sortDir: "asc" | "desc" = opts.initialSort?.dir ?? "desc";
  let showAll = false;

  const draw = () => {
    const colByKey = new Map(opts.columns.map((c) => [c.key, c]));
    const activeCol = sortKey ? colByKey.get(sortKey) : undefined;
    let sortedRows = [...opts.rows];

    if (activeCol?.sortValue) {
      const getter = activeCol.sortValue;
      sortedRows.sort((a, b) => {
        const va = getter(a);
        const vb = getter(b);
        let cmp = 0;
        if (typeof va === "number" && typeof vb === "number") {
          cmp = va - vb;
        } else {
          cmp = String(va).localeCompare(String(vb));
        }
        return sortDir === "asc" ? cmp : -cmp;
      });
    }
    const hiddenRows = opts.limit && !showAll ? Math.max(0, sortedRows.length - opts.limit) : 0;
    if (hiddenRows) sortedRows = sortedRows.slice(0, opts.limit);

    const headCells = opts.columns
      .map((col) => {
        const alignCls = col.align === "right" ? "num" : "";
        const sortable = Boolean(col.sortValue);
        const isCurrent = sortKey === col.key;
        const ariaSort = sortable
          ? isCurrent
            ? sortDir === "asc"
              ? "ascending"
              : "descending"
            : "none"
          : undefined;
        const arrow = sortable
          ? `<span class="sort-ind" aria-hidden="true">${isCurrent ? (sortDir === "asc" ? "▲" : "▼") : "⇅"}</span>`
          : "";
        const explain = col.explainKey ? explainBtn(col.explainKey) : "";
        const content = sortable
          ? `<button type="button" class="sort-btn" data-sort-key="${escapeHtml(col.key)}">${escapeHtml(col.label)}${arrow}</button>${explain}`
          : `<span>${escapeHtml(col.label)}</span>${explain}`;
        return `<th class="${alignCls}${sortable ? " sortable" : ""}${col.cls ? ` ${col.cls}` : ""}"${ariaSort ? ` aria-sort="${ariaSort}"` : ""}><span class="th-inner">${content}</span></th>`;
      })
      .join("");

    const bodyRows =
      sortedRows.length > 0
        ? sortedRows
            .map((row, idx) => {
              const clickable = Boolean(opts.onRowClick);
              const hasRowIdx = clickable || Boolean(opts.onRowHover);
              const active = opts.isRowActive ? opts.isRowActive(row) : false;
              const cls = [clickable ? "clickable" : "", active ? "active-row" : ""]
                .filter(Boolean)
                .join(" ");
              const titleAttr = opts.rowTitle ? ` title="${escapeHtml(opts.rowTitle(row))}"` : "";
              const interactiveAttrs = hasRowIdx
                ? `${clickable ? ` tabindex="0"` : ""} data-row-idx="${idx}"`
                : "";
              const cells = opts.columns
                .map(
                  (col) =>
                    `<td class="${col.align === "right" ? "num" : ""}${col.cls ? ` ${col.cls}` : ""}">${col.render(row)}</td>`
                )
                .join("");
              return `<tr${cls ? ` class="${cls}"` : ""}${titleAttr}${interactiveAttrs}>${cells}</tr>`;
            })
            .join("")
        : `<tr><td colspan="${opts.columns.length}" class="table-empty">${escapeHtml(
            opts.emptyMessage ?? "No rows to display."
          )}</td></tr>`;

    container.innerHTML = `
      <div class="table-scroll">
        <table>
          <thead><tr>${headCells}</tr></thead>
          <tbody>${bodyRows}</tbody>
        </table>
      </div>
      ${
        hiddenRows
          ? `<button type="button" class="btn-ghost btn-sm table-show-all">Show all ${opts.rows.length.toLocaleString()} ${escapeHtml(opts.limitNoun ?? "rows")}</button>`
          : ""
      }
    `;

    container.querySelector<HTMLButtonElement>(".table-show-all")?.addEventListener("click", () => {
      showAll = true;
      draw();
      // The button has gone, so move focus to the first row it revealed.
      container.querySelectorAll<HTMLElement>("tbody tr")[opts.limit ?? 0]?.focus();
    });

    container.querySelectorAll<HTMLButtonElement>(".sort-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.sortKey!;
        if (sortKey === key) {
          sortDir = sortDir === "asc" ? "desc" : "asc";
        } else {
          sortKey = key;
          const col = colByKey.get(key);
          const sample = opts.rows[0] && col?.sortValue ? col.sortValue(opts.rows[0]) : 0;
          sortDir = typeof sample === "string" ? "asc" : "desc";
        }
        draw();
      });
    });

    if (opts.onRowClick) {
      const clickHandler = opts.onRowClick;
      container.querySelectorAll<HTMLTableRowElement>("tr[data-row-idx]").forEach((tr) => {
        const idx = Number(tr.dataset.rowIdx);
        tr.addEventListener("click", (e) => {
          const t = e.target as HTMLElement | null;
          if (t?.closest("button, a")) return;
          clickHandler(sortedRows[idx], idx);
        });
        tr.addEventListener("keydown", (e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            clickHandler(sortedRows[idx], idx);
          }
        });
      });
    }

    if (opts.onRowHover) {
      const hoverHandler = opts.onRowHover;
      container.querySelectorAll<HTMLTableRowElement>("tr[data-row-idx]").forEach((tr) => {
        const idx = Number(tr.dataset.rowIdx);
        tr.addEventListener("mouseenter", () => hoverHandler(sortedRows[idx]));
        tr.addEventListener("focus", () => hoverHandler(sortedRows[idx]));
      });
      const tbody = container.querySelector("tbody");
      if (tbody) {
        tbody.addEventListener("mouseleave", () => hoverHandler(null));
        tbody.addEventListener("focusout", (e) => {
          const next = (e as FocusEvent).relatedTarget as Node | null;
          if (!next || !tbody.contains(next)) {
            hoverHandler(null);
          }
        });
      }
    }
  };

  draw();
}
