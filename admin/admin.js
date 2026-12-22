// Moderation: held and reported sightings, users and the moderation log. The server checks admin rights.
const status = document.querySelector("#adminStatus");
const tabs = document.querySelector("#tabs");
const panel = document.querySelector("#panel");

let data = null;
let tab = "pending";

const ACTION_NAMES = { approve: "godkjente", delete: "slettet", ban: "utestengte", unban: "opphevet utestengning av" };

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatTime(iso) {
  return new Date(iso).toLocaleString("nb-NO", { dateStyle: "short", timeStyle: "short" });
}

function setStatus(message, type = "") {
  status.textContent = message;
  status.className = type ? `admin-status ${type}` : "admin-status";
}

async function request(url, options = {}) {
  const response = await fetch(url, { credentials: "same-origin", ...options });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw Object.assign(new Error(payload.error || "Noe gikk galt."), { status: response.status });
  }
  return payload;
}

function sightingCard(item) {
  const owner = item.owner_name;
  const flagged = item.flags.length > 0;
  return `
    <article class="item${flagged ? " flagged" : ""}">
      <header>
        <strong>${escapeHtml(item.stop_name)}${item.route ? ` · linje ${escapeHtml(item.route)}` : ""}</strong>
        <span class="meta">${formatTime(item.created_at)}</span>
      </header>
      <p class="note">${item.note ? escapeHtml(item.note) : "<span class='empty'>Ingen beskrivelse</span>"}</p>
      <p class="meta">
        Av ${owner ? escapeHtml(owner) : "anonym"}${item.owner_banned ? " (utestengt)" : ""}
        · ${item.reports_count} rapport${item.reports_count === 1 ? "" : "er"}
        · ${item.likes_count} bekreftelse${item.likes_count === 1 ? "" : "r"}
        · <a href="https://www.openstreetmap.org/?mlat=${item.lat}&amp;mlon=${item.lon}#map=17/${item.lat}/${item.lon}" target="_blank" rel="noopener noreferrer">kart</a>
      </p>
      ${flagged ? `<div class="flags">${item.flags.map((flag) => `<span class="flag">${escapeHtml(flag)}</span>`).join("")}</div>` : ""}
      <div class="actions">
        ${item.status === "pending" || item.reports_count ? `<button type="button" class="approve" data-kind="sightings" data-target="${escapeHtml(item.id)}" data-action="approve">${item.status === "pending" ? "Godkjenn og vis" : "Behold og fjern rapporter"}</button>` : ""}
        <button type="button" class="danger" data-kind="sightings" data-target="${escapeHtml(item.id)}" data-action="delete">Slett</button>
        ${owner && !item.owner_banned ? `<button type="button" class="danger" data-kind="users" data-target="${escapeHtml(owner)}" data-action="ban">Utesteng ${escapeHtml(owner)}</button>` : ""}
      </div>
    </article>`;
}

function usersTable(users) {
  if (!users.length) return "<p class='empty'>Ingen brukere ennå.</p>";
  const rows = users.map((user) => `
    <tr>
      <td>${escapeHtml(user.username)}${user.is_admin ? " (admin)" : ""}</td>
      <td>${formatTime(user.created_at)}</td>
      <td>${user.sightings_count}</td>
      <td>${user.xp}</td>
      <td>${user.is_admin ? "" : user.banned
        ? `<div class="actions"><button type="button" data-kind="users" data-target="${escapeHtml(user.username)}" data-action="unban">Opphev utestengning</button></div>`
        : `<div class="actions"><button type="button" class="danger" data-kind="users" data-target="${escapeHtml(user.username)}" data-action="ban">Utesteng</button></div>`}</td>
    </tr>`).join("");
  return `<div class="item"><table>
    <thead><tr><th>Bruker</th><th>Opprettet</th><th>Observasjoner</th><th>XP</th><th></th></tr></thead>
    <tbody>${rows}</tbody></table></div>`;
}

function logTable(log) {
  if (!log.length) return "<p class='empty'>Ingen handlinger de siste 30 dagene.</p>";
  const rows = log.map((entry) => `
    <tr>
      <td>${formatTime(entry.at)}</td>
      <td>${escapeHtml(entry.admin)} ${ACTION_NAMES[entry.action] ?? escapeHtml(entry.action)} ${escapeHtml(entry.target)}</td>
      <td>${escapeHtml(entry.detail)}</td>
    </tr>`).join("");
  return `<div class="item"><table>
    <thead><tr><th>Tid</th><th>Handling</th><th>Observasjon</th></tr></thead>
    <tbody>${rows}</tbody></table></div>`;
}

const EMPTY = {
  pending: "Ingen observasjoner venter på godkjenning.",
  reported: "Ingen aktive observasjoner er rapportert.",
  active: "Ingen andre aktive observasjoner.",
};

function render() {
  for (const key of ["pending", "reported", "active"]) {
    tabs.querySelector(`[data-count="${key}"]`).textContent = data[key].length;
  }
  tabs.querySelectorAll("[data-tab]").forEach((button) => button.setAttribute("aria-selected", String(button.dataset.tab === tab)));
  if (tab === "users") panel.innerHTML = usersTable(data.users);
  else if (tab === "log") panel.innerHTML = logTable(data.log);
  else panel.innerHTML = data[tab].map(sightingCard).join("") || `<p class="empty">${EMPTY[tab]}</p>`;
}

async function load() {
  try {
    data = await request("/api/admin/overview");
  } catch (error) {
    tabs.hidden = true;
    panel.innerHTML = error.status === 401 ? "<p><a href='/'>Logg inn i appen</a> med en administratorkonto, og kom tilbake hit.</p>" : "";
    setStatus(error.message, "error");
    return;
  }
  tabs.hidden = false;
  if (status.textContent === "Laster…") setStatus("");
  render();
}

tabs.addEventListener("click", (event) => {
  const button = event.target.closest("[data-tab]");
  if (!button || !data) return;
  tab = button.dataset.tab;
  render();
});

const QUESTIONS = {
  delete: "Slette observasjonen for godt?",
  ban: (name) => `Utestenge ${name}? Brukeren logges ut, og alle de aktive observasjonene deres slettes.`,
};

panel.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-action]");
  if (!button) return;
  const { kind, target, action } = button.dataset;
  const question = typeof QUESTIONS[action] === "function" ? QUESTIONS[action](target) : QUESTIONS[action];
  if (question && !confirm(question)) return;
  button.disabled = true;
  try {
    await request(`/api/admin/${kind}/${encodeURIComponent(target)}/${action}`, { method: "POST" });
  } catch (error) {
    button.disabled = false;
    setStatus(error.message, "error");
    return;
  }
  setStatus({ approve: "Godkjent.", delete: "Slettet.", ban: `${target} er utestengt.`, unban: `${target} kan logge inn igjen.` }[action], "ok");
  load();
});

load();
// New reports arrive while the panel is open.
setInterval(load, 30000);
