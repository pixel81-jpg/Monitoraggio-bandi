import { escapeHtml, buildItems, filterItems } from "./dashboard.js";

let allItems = [];
let activeCategory = "";

async function loadData() {
  const info = document.getElementById("results-info");
  try {
    const [sitesRes, stateRes] = await Promise.all([
      fetch("./sites.json?t=" + Date.now()),
      fetch("./state.json?t=" + Date.now())
    ]);

    if (!sitesRes.ok || !stateRes.ok) {
      throw new Error("Impossibile leggere sites.json o state.json.");
    }

    const sites = await sitesRes.json();
    const state = await stateRes.json();

    allItems = buildItems(sites, state);

    document.getElementById("stat-total").textContent = allItems.length;
    document.getElementById("stat-sites").textContent = sites.length;

    const enteSelect = document.getElementById("ente-filter");
    const uniqueEnti = [...new Set(allItems.map(i => i.ente))].sort();
    for (const ente of uniqueEnti) {
      const opt = document.createElement("option");
      opt.value = ente;
      opt.textContent = ente;
      enteSelect.appendChild(opt);
    }

    render();
  } catch (err) {
    info.textContent = "Errore nel caricamento dei dati: " + err.message;
    document.getElementById("cards").innerHTML =
      '<div class="empty">Verifica che <code>sites.json</code> e <code>state.json</code> siano presenti nella stessa cartella di <code>index.html</code>.</div>';
  }
}

function render() {
  const filtered = filterItems(allItems, {
    query: document.getElementById("search").value,
    area: document.getElementById("area-filter").value,
    ente: document.getElementById("ente-filter").value,
    category: activeCategory
  });

  document.getElementById("stat-filtered").textContent = filtered.length;
  document.getElementById("results-info").textContent =
    filtered.length === 1 ? "1 risultato trovato" : `${filtered.length} risultati trovati`;

  const container = document.getElementById("cards");
  if (!filtered.length) {
    container.innerHTML = '<div class="empty">Nessun bando o aggiornamento corrisponde ai filtri selezionati.</div>';
    return;
  }

  container.innerHTML = filtered.map(item => `
    <article class="card">
      <div class="card-meta">
        <div>
          <span class="badge area-${escapeHtml(item.area)}">${escapeHtml(item.area)}</span>
          <span class="badge-cat">${escapeHtml(item.category)}</span>
        </div>
        <span class="ente">${escapeHtml(item.ente)}</span>
      </div>
      <h2 class="card-title">
        <a href="${escapeHtml(item.href)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.title)}</a>
      </h2>
      <div class="card-footer">
        <a href="${escapeHtml(item.sourceUrl)}" target="_blank" rel="noopener noreferrer">Vai al portale →</a>
      </div>
    </article>
  `).join("");
}

document.getElementById("search").addEventListener("input", render);
document.getElementById("area-filter").addEventListener("change", render);
document.getElementById("ente-filter").addEventListener("change", render);

document.querySelectorAll("#category-chips .chip").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#category-chips .chip").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    activeCategory = btn.dataset.cat;
    render();
  });
});

document.getElementById("reset-btn").addEventListener("click", () => {
  document.getElementById("search").value = "";
  document.getElementById("area-filter").value = "";
  document.getElementById("ente-filter").value = "";
  activeCategory = "";
  document.querySelectorAll("#category-chips .chip").forEach(b => b.classList.remove("active"));
  document.querySelector('#category-chips .chip[data-cat=""]').classList.add("active");
  render();
});

loadData();
