// intervenants.js — Page « Par intervenant » : classement par taux de problèmes,
// e-mail de rappel, exclusion des relances et fiche détaillée (modale).

let donnees = [];        // stats par intervenant (API /api/stats_intervenants)
let moyenneTaux = 0;
let emails = {};         // { intervenant: email }
let exclus = new Set();  // intervenants exclus des relances
let graphique = null;

function moisLabel(m) {
  const noms = ["janv.","févr.","mars","avr.","mai","juin","juil.","août","sept.","oct.","nov.","déc."];
  const [y, mo] = m.split("-");
  return `${noms[parseInt(mo, 10) - 1]} ${y}`;
}

function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[c]));
}

// Recherche sans tenir compte des accents ni des majuscules
function normaliser(s) {
  return String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
}

async function getJson(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(url + " : " + r.status);
  return r.json();
}

async function init() {
  document.getElementById("f-mois").addEventListener("change", charger);
  let minuterie = null;
  document.getElementById("f-search").addEventListener("input", () => {
    clearTimeout(minuterie);
    minuterie = setTimeout(afficher, 150);
  });
  document.getElementById("m-close").addEventListener("click", fermerFiche);
  document.getElementById("modal").addEventListener("click", e => {
    if (e.target.id === "modal") fermerFiche();
  });
  document.addEventListener("keydown", e => { if (e.key === "Escape") fermerFiche(); });

  try {
    const [mois, em, ex] = await Promise.all([
      getJson("/api/mois"),
      getJson("/api/intervenant_emails"),
      getJson("/api/intervenant_exclusion"),
    ]);
    const selM = document.getElementById("f-mois");
    (mois || []).forEach(m => selM.add(new Option(moisLabel(m), m)));
    emails = em || {};
    exclus = new Set(ex || []);
  } catch (e) {
    console.error(e);
  }
  charger();
}

async function charger() {
  const mois = document.getElementById("f-mois").value;
  const tbody = document.getElementById("table-body");
  tbody.innerHTML = `<tr><td colspan="11" class="empty-state">Chargement…</td></tr>`;
  try {
    const d = await getJson("/api/stats_intervenants" + (mois ? "?mois=" + encodeURIComponent(mois) : ""));
    donnees = d.intervenants || [];
    moyenneTaux = d.moyenne_taux || 0;
    afficher();
  } catch (e) {
    console.error(e);
    tbody.innerHTML = `<tr><td colspan="11" class="empty-state">Impossible de charger les données. Rechargez la page.</td></tr>`;
    document.getElementById("count").textContent = "";
  }
}

function afficher() {
  const terme = normaliser(document.getElementById("f-search").value.trim());
  const liste = terme ? donnees.filter(d => normaliser(d.intervenant).includes(terme)) : donnees;
  const tbody = document.getElementById("table-body");

  document.getElementById("count").textContent =
    `${liste.length} intervenant${liste.length > 1 ? "s" : ""} · taux moyen ${moyenneTaux} %`;

  if (!liste.length) {
    tbody.innerHTML = `<tr><td colspan="11" class="empty-state">${
      terme ? "Aucun intervenant ne correspond à cette recherche." : "Aucune donnée pour cette période."}</td></tr>`;
    return;
  }

  tbody.innerHTML = liste.map(d => {
    const nom = escapeHtml(d.intervenant);
    const classeTaux = d.taux > moyenneTaux ? "taux-high" : "taux-ok";
    return `
    <tr>
      <td><button class="btn-link" data-fiche="${nom}" title="Voir la fiche détaillée">${nom}</button></td>
      <td>${d.total}</td>
      <td>${d.problemes}</td>
      <td><span class="taux-badge ${classeTaux}">${d.taux} %</span></td>
      <td>${d.manquees}</td>
      <td>${d.partiels}</td>
      <td>${d.courtes}</td>
      <td>${d.longues}</td>
      <td><input type="email" class="email-input" data-nom="${nom}" value="${escapeHtml(emails[d.intervenant] || "")}"
                 placeholder="adresse e-mail"
                 style="min-width:210px;border:1px solid var(--border);border-radius:8px;padding:6px 9px;font-size:13px;font-family:inherit" /></td>
      <td style="text-align:center"><input type="checkbox" class="exclu-input" data-nom="${nom}"
                 ${exclus.has(d.intervenant) ? "checked" : ""} title="Ne jamais envoyer de relance à cet intervenant" /></td>
      <td></td>
    </tr>`;
  }).join("");

  tbody.querySelectorAll("[data-fiche]").forEach(b =>
    b.addEventListener("click", () => ouvrirFiche(b.dataset.fiche)));
  tbody.querySelectorAll(".email-input").forEach(el =>
    el.addEventListener("change", () => enregistrerEmail(el)));
  tbody.querySelectorAll(".exclu-input").forEach(el =>
    el.addEventListener("change", () => enregistrerExclusion(el)));
}

async function enregistrerEmail(el) {
  const intervenant = el.dataset.nom;
  const email = el.value.trim();
  if (!email) return; // l'API exige une adresse
  try {
    const r = await fetch("/api/intervenant_emails", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ intervenant, email }),
    });
    if (!r.ok) throw new Error(r.status);
    emails[intervenant] = email;
    el.style.borderColor = "#1E8849";
    setTimeout(() => { el.style.borderColor = ""; }, 1200);
  } catch (e) {
    el.style.borderColor = "#C0392B";
    alert("L'adresse e-mail n'a pas pu être enregistrée.");
  }
}

async function enregistrerExclusion(el) {
  const intervenant = el.dataset.nom;
  try {
    const r = await fetch("/api/intervenant_exclusion", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ intervenant, exclu: el.checked }),
    });
    if (!r.ok) throw new Error(r.status);
    if (el.checked) exclus.add(intervenant); else exclus.delete(intervenant);
  } catch (e) {
    el.checked = !el.checked;
    alert("Le changement n'a pas pu être enregistré.");
  }
}

// ---- Fiche détaillée ----
async function ouvrirFiche(nom) {
  const modal = document.getElementById("modal");
  document.getElementById("m-nom").textContent = nom;
  ["m-total", "m-probs", "m-manq", "m-clients"].forEach(id => document.getElementById(id).textContent = "…");
  document.getElementById("m-taux").textContent = "";
  document.getElementById("m-compare").textContent = "";
  modal.style.display = "flex";

  try {
    const d = await getJson("/api/detail_intervenant?intervenant=" + encodeURIComponent(nom));
    const g = d.global || {};
    document.getElementById("m-total").textContent = g.total ?? 0;
    document.getElementById("m-probs").textContent = g.problemes ?? 0;
    document.getElementById("m-taux").textContent = `${g.taux ?? 0} %`;
    document.getElementById("m-manq").textContent = g.manquees ?? 0;
    document.getElementById("m-clients").textContent = g.nb_clients ?? 0;

    // Détail des problèmes : la somme fait bien le total « À problèmes »
    let det = document.getElementById("m-detail");
    if (!det) {
      det = document.createElement("p");
      det.id = "m-detail";
      det.style.cssText = "margin:12px 0 0;font-size:14px;color:var(--text)";
      document.getElementById("m-compare").before(det);
    }
    det.innerHTML = `Les <strong>${g.problemes ?? 0}</strong> interventions à problèmes se répartissent en :
      <strong>${g.manquees ?? 0}</strong> manquée(s) ·
      <strong>${g.partiels ?? 0}</strong> badgeage(s) partiel(s) ·
      <strong>${g.courtes ?? 0}</strong> trop courte(s) ·
      <strong>${g.longues ?? 0}</strong> trop longue(s) <span style="color:var(--text-muted)">(dépassement de 15 min ou plus)</span>.`;

    const ecart = Math.round(((g.taux || 0) - moyenneTaux) * 10) / 10;
    const cmp = document.getElementById("m-compare");
    if (ecart > 0) {
      cmp.textContent = `${ecart} point${ecart > 1 ? "s" : ""} au-dessus de la moyenne des intervenants (${moyenneTaux} %).`;
      cmp.className = "compare-line high";
    } else {
      cmp.textContent = ecart === 0
        ? `Dans la moyenne des intervenants (${moyenneTaux} %).`
        : `${Math.abs(ecart)} point${Math.abs(ecart) > 1 ? "s" : ""} en dessous de la moyenne des intervenants (${moyenneTaux} %).`;
      cmp.className = "compare-line ok";
    }
    dessinerGraphique(d.evolution || []);
  } catch (e) {
    console.error(e);
    document.getElementById("m-compare").textContent = "Impossible de charger la fiche de cet intervenant.";
    document.getElementById("m-compare").className = "compare-line high";
  }
}

function fermerFiche() {
  document.getElementById("modal").style.display = "none";
}

function dessinerGraphique(evo) {
  if (graphique) { graphique.destroy(); graphique = null; }
  if (typeof Chart === "undefined" || !evo.length) return;
  const serie = (cle, label, couleur) => ({
    label, data: evo.map(e => e[cle] || 0), backgroundColor: couleur, borderRadius: 3, stack: "p",
  });
  graphique = new Chart(document.getElementById("m-chart"), {
    type: "bar",
    data: {
      labels: evo.map(e => moisLabel(e.mois)),
      datasets: [
        serie("manquees", "Manquées", "#E2552F"),
        serie("partiels", "Badgeages partiels", "#F2A33A"),
        serie("courtes", "Trop courtes", "#1B2A6B"),
        serie("longues", "Trop longues", "#00BBB4"),
      ],
    },
    options: {
      responsive: true,
      plugins: { legend: { position: "bottom" } },
      scales: { x: { stacked: true, grid: { display: false } }, y: { stacked: true, beginAtZero: true, ticks: { precision: 0 } } },
    },
  });
}

init();
