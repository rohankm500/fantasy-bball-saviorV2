// Shows a player's card when the mouse is on their name, anywhere on the page. It only reads the
// page's text, so it works in dropdowns and sentences without changing them.
export default function ({ data, parentElement }) {
  // It has nothing to show by itself, so don't leave a gap for it.
  const slot = parentElement.closest('[data-testid="stElementContainer"]');
  if (slot) slot.style.position = "absolute";

  document.getElementById("player-card")?.remove();
  const card = make("div");
  card.id = "player-card";
  card.setAttribute("role", "tooltip");
  document.body.append(card);

  const byName = new Map();                       // data starts with the most-rostered player
  for (const [id, p] of data.players) if (!byName.has(p.name)) byName.set(p.name, id);
  const names = [...byName.keys()].sort((a, b) => b.length - a.length);
  const players = new Map(data.players.map(([id, p]) => [String(id), p]));
  let shown = null, touch = false, waiting = 0;

  function hide() {
    card.style.display = "none";
    shown = null;
  }

  function fill(id, p, open) {
    const top = make("div", "pt-top"), about = make("div");
    about.append(make("div", "pt-title", p.name), make("div", "", p.about));
    if (p.injury) about.append(make("div", "", p.injury));
    top.append(photo(id, p.name, 96, 70), about);
    const stats = make("div", "pt-stats");
    data.labels.forEach((label, i) => {
      const s = make("div");
      s.append(make("div", "pt-label", label), make("div", "pt-value", p.stats[i]));
      stats.append(s);
    });
    card.replaceChildren(top, stats);
    if (open) {
      const b = make("button", "", "See the math");
      b.onclick = () => { hide(); open(); };
      card.append(b);
    }
  }

  function show(found, x, y, open) {
    const p = players.get(String(found));
    if (!p) return hide();
    const what = `${found} ${Boolean(open)}`;
    if (shown !== what) {
      const theme = getComputedStyle(parentElement);
      for (const v of ["background-color", "secondary-background-color", "text-color",
        "border-color", "font"]) card.style.setProperty(`--st-${v}`, theme.getPropertyValue(`--st-${v}`));
      fill(found, p, open);
      shown = what;
    }
    card.classList.toggle("pt-tapped", Boolean(open));
    card.style.display = "block";
    const w = card.offsetWidth, h = card.offsetHeight;
    card.style.left = `${Math.max(8, Math.min(x + 14, innerWidth - w - 8))}px`;
    card.style.top = `${Math.max(8, y + 16 + h > innerHeight - 8 ? y - h - 12 : y + 16)}px`;
  }

  function nameAt(x, y) {
    const at = document.caretPositionFromPoint?.(x, y);
    const node = at ? at.offsetNode : document.caretRangeFromPoint?.(x, y)?.startContainer;
    if (node?.nodeType !== Node.TEXT_NODE) return null;
    const text = node.textContent, range = document.createRange(), taken = [];
    for (const name of names) {
      for (let i = text.indexOf(name); i >= 0; i = text.indexOf(name, i + 1)) {
        const end = i + name.length;
        if (taken.some(([a, b]) => i < b && end > a)) continue;     // part of a longer name
        taken.push([i, end]);
        range.setStart(node, i);
        range.setEnd(node, end);
        for (const r of range.getClientRects())
          if (x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) return byName.get(name);
      }
    }
    return null;
  }

  function look(target, x, y, tapped) {
    if (card.contains(target)) return;
    const cell = target.closest?.("[data-player]");
    const found = cell ? cell.dataset.player : nameAt(x, y);
    if (found) show(found, x, y, tapped ? cell?.openDetails : null);
    else hide();
  }

  const stop = new AbortController(), on = (type, act, more) =>
    document.addEventListener(type, act, { signal: stop.signal, ...more });
  on("pointerdown", e => { touch = e.pointerType === "touch"; }, { capture: true });
  on("pointermove", e => {
    if (e.pointerType === "touch") return;
    cancelAnimationFrame(waiting);
    waiting = requestAnimationFrame(() => look(e.target, e.clientX, e.clientY, false));
  });
  on("click", e => {
    if (!touch || !e.detail) return card.contains(e.target) ? null : hide();
    look(e.target, e.clientX, e.clientY, true);
    // On a phone the first tap shows the card, which has its own button for the details.
    if (e.target.closest?.("[data-player]")?.openDetails) e.stopPropagation();
  }, { capture: true });
  on("focusin", e => {
    if (!e.target.matches?.("[data-player]:focus-visible")) return;
    const r = e.target.getBoundingClientRect();
    show(e.target.dataset.player, r.left, r.bottom - 10, null);
  });
  on("focusout", () => { if (!card.classList.contains("pt-tapped")) hide(); });
  on("keydown", e => { if (e.key === "Escape") hide(); });
  on("scroll", hide, { capture: true, passive: true });
  document.documentElement.addEventListener("pointerleave", e => {
    if (e.pointerType !== "touch") hide();       // lifting a finger counts as leaving
  }, { signal: stop.signal });

  return () => {
    stop.abort();
    cancelAnimationFrame(waiting);
    card.remove();
  };
}
