// Added to the top of both scripts. Text always goes in as plain text, never as HTML.
function make(tag, className, text) {
  const e = document.createElement(tag);
  if (className) e.className = className;
  if (text != null) e.textContent = text;
  return e;
}

// ESPN's headshot, or the player's initials if there isn't one.
function photo(id, name, width, height) {
  const img = make("img", "pt-photo");
  img.alt = "";
  img.loading = "lazy";
  img.referrerPolicy = "no-referrer";
  img.onerror = () => img.replaceWith(make("span", "pt-photo",
    name.split(" ").slice(0, 2).map(w => w[0]).join("")));
  img.src = "https://a.espncdn.com/combiner/i?img=/i/headshots/nba/players/full/"
    + `${Number(id)}.png&w=${width * 2}&h=${height * 2}`;
  return img;
}
