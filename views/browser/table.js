// A sortable table that can hold players. hover.js shows a card for anything with data-player.
const kept = new WeakMap();    // the sorting and scrolling, so a rerun doesn't lose them

export default function ({ data, parentElement, setTriggerValue }) {
  const state = kept.get(parentElement) ?? { column: null, down: false, top: 0, left: 0 };
  kept.set(parentElement, state);
  const box = make("div", "pt-scroll" + (data.wrap ? " pt-wrap" : ""));
  if (data.height) box.style.maxHeight = `${data.height}px`;
  box.onscroll = () => { state.top = box.scrollTop; state.left = box.scrollLeft; };
  const table = make("table"), head = make("tr"), body = make("tbody");
  const top = make("thead");
  top.append(head);
  table.append(top, body);
  box.append(table);

  function player([id, name], row) {
    const e = make(data.clickable ? "button" : "span", "pt-player");
    e.dataset.player = id;
    e.tabIndex = 0;
    e.append(photo(id, name, 34, 26), make("span", "pt-name", name));
    if (data.clickable) {
      e.openDetails = () => setTriggerValue("clicked", row);
      e.onclick = e.openDetails;
    }
    return e;
  }

  const rows = data.rows.map((cells, row) => {
    const tr = make("tr");
    cells.forEach((cell, i) => {
      const c = data.columns[i];
      const td = make("td", c.number ? "pt-number" : c.wide ? "pt-wide" : "");
      if (cell.parts) {
        td.classList.add("pt-people");
        for (const part of cell.parts)
          td.append(Array.isArray(part) ? player(part, row)
            : part === "\n" ? make("br") : make("span", "pt-words", part));
      } else td.textContent = cell.text;
      tr.append(td);
    });
    return tr;
  });

  const value = (row, i) => {
    const cell = data.rows[row][i];
    return cell.parts ? cell.parts.map(p => Array.isArray(p) ? p[1] : p).join("")
      : data.columns[i].number ? cell.value : cell.text;
  };
  function draw() {
    const order = rows.map((_, n) => n), i = state.column;
    if (i != null) order.sort((a, b) => {
      const x = value(a, i), y = value(b, i), emptyX = x == null || x === "",
        emptyY = y == null || y === "";
      if (emptyX || emptyY) return emptyX - emptyY || a - b;    // blanks go last
      const more = typeof x === "number" ? x - y : x.localeCompare(y);
      return (state.down ? -more : more) || a - b;
    });
    body.replaceChildren(...order.map(n => rows[n]));
    [...head.children].forEach((th, n) => {
      const on = n === i;
      th.setAttribute("aria-sort", on ? (state.down ? "descending" : "ascending") : "none");
      th.querySelector(".pt-arrow").textContent = on ? (state.down ? " ↓" : " ↑") : "";
    });
  }

  if (state.column >= data.columns.length) state.column = null;
  data.columns.forEach((c, i) => {
    const th = make("th", c.number ? "pt-number" : "");
    const label = make(data.wrap ? "span" : "button", "", c.name + (c.help ? " ⓘ" : ""));
    label.append(make("span", "pt-arrow"));
    if (c.help) th.title = c.help;
    if (!data.wrap) label.onclick = () => {       // best first, then worst first, then as it came
      const first = Boolean(c.number);
      if (state.column !== i) Object.assign(state, { column: i, down: first });
      else if (state.down === first) state.down = !first;
      else state.column = null;
      draw();
    };
    th.append(label);
    head.append(th);
  });
  draw();
  parentElement.querySelector(".pt-root").replaceChildren(box);
  box.scrollTop = state.top;
  box.scrollLeft = state.left;
}
