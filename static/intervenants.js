// intervenants.js — Page « Par intervenant » : classement par taux de problèmes,
// e-mail de rappel, exclusion des relances et fiche détaillée (modale).

let donnees = [];        // stats par intervenant (API /api/stats_intervenants)
let moyenneTaux = 0;
let misDeCote = [];      // archivés et stagiaires (hors classement)
let emails = {};         // { intervenant: email }
let exclus = new Set();  // intervenants exclus des relances
let graphique = null;
let listeMois = [];      // mois disponibles, du plus récent au plus ancien
let evolution = {};      // { intervenant: écart de taux en points vs mois précédent }
let moisCompares = null; // { actuel, precedent }

// Pastille de taux sur 3 niveaux (mêmes seuils que le suivi mensuel)
function classeTaux(t) {
  return t >= 10 ? "taux-rouge" : t >= 5 ? "taux-orange" : "taux-vert";
}

function moisPrecedent(m) {
  let [y, mo] = m.split("-").map(Number);
  mo -= 1; if (mo === 0) { mo = 12; y -= 1; }
  return `${y}-${String(mo).padStart(2, "0")}`;
}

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
  document.getElementById("f-sans-email").addEventListener("change", afficher);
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
    listeMois = (mois || []).slice().sort().reverse();
    listeMois.forEach(m => selM.add(new Option(moisLabel(m), m)));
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
    misDeCote = d.mis_de_cote || [];
    await chargerEvolution(mois);
    afficher();
  } catch (e) {
    console.error(e);
    tbody.innerHTML = `<tr><td colspan="11" class="empty-state">Impossible de charger les données. Rechargez la page.</td></tr>`;
    document.getElementById("count").textContent = "";
  }
}

// Évolution du taux : mois choisi comparé au mois d'avant.
// Avec « Tous les mois » : dernier mois disponible comparé au précédent.
async function chargerEvolution(mois) {
  evolution = {}; moisCompares = null;
  const actuel = mois || listeMois[0];
  if (!actuel) return majLegendeEvolution();
  const precedent = moisPrecedent(actuel);
  if (!listeMois.includes(precedent)) return majLegendeEvolution();
  try {
    const [a, p] = await Promise.all([
      mois ? Promise.resolve({ intervenants: donnees })
           : getJson("/api/stats_intervenants?mois=" + encodeURIComponent(actuel)),
      getJson("/api/stats_intervenants?mois=" + encodeURIComponent(precedent)),
    ]);
    const avant = {};
    (p.intervenants || []).forEach(x => { if (x.total > 0) avant[x.intervenant] = x.taux; });
    (a.intervenants || []).forEach(x => {
      if (x.total > 0 && x.intervenant in avant) {
        evolution[x.intervenant] = Math.round((x.taux - avant[x.intervenant]) * 10) / 10;
      }
    });
    moisCompares = { actuel, precedent };
  } catch (e) {
    console.error(e);
  }
  majLegendeEvolution();
}

function majLegendeEvolution() {
  const el = document.getElementById("evo-legende");
  if (!el) return;
  el.innerHTML = moisCompares
    ? `Flèche : évolution du taux de <strong>${moisLabel(moisCompares.actuel)}</strong> par rapport à ${moisLabel(moisCompares.precedent)}
       (<span class="evo pire" style="margin:0">▲ se dégrade</span>, <span class="evo mieux" style="margin:0">▼ s'améliore</span>)`
    : "";
}

function badgeEvolution(nom) {
  if (!(nom in evolution)) return "";
  const e = evolution[nom];
  const titre = moisCompares ? `${moisLabel(moisCompares.actuel)} par rapport à ${moisLabel(moisCompares.precedent)}` : "";
  if (Math.abs(e) < 0.5) return `<span class="evo egal" title="Stable : ${titre}">=</span>`;
  const v = String(Math.abs(e)).replace(".", ",");
  return e > 0
    ? `<span class="evo pire" title="Se dégrade : ${titre}">▲ +${v} pt</span>`
    : `<span class="evo mieux" title="S'améliore : ${titre}">▼ −${v} pt</span>`;
}

function afficher() {
  afficherMisDeCote();
  const terme = normaliser(document.getElementById("f-search").value.trim());
  const sansEmail = document.getElementById("f-sans-email").checked;
  const liste = donnees.filter(d =>
    (!terme || normaliser(d.intervenant).includes(terme)) &&
    (!sansEmail || !emails[d.intervenant]));
  const tbody = document.getElementById("table-body");

  const nbSansEmail = donnees.filter(d => !emails[d.intervenant]).length;
  document.getElementById("count").textContent =
    `${liste.length} intervenant${liste.length > 1 ? "s" : ""} · taux moyen ${moyenneTaux} %` +
    (nbSansEmail ? ` · ${nbSansEmail} sans e-mail` : "");

  if (!liste.length) {
    tbody.innerHTML = `<tr><td colspan="11" class="empty-state">${
      (terme || sansEmail) ? "Aucun intervenant ne correspond à ces filtres." : "Aucune donnée pour cette période."}</td></tr>`;
    return;
  }

  tbody.innerHTML = liste.map(d => {
    const nom = escapeHtml(d.intervenant);
    const aEmail = !!emails[d.intervenant];
    return `
    <tr>
      <td><button class="btn-link" data-fiche="${nom}" title="Voir la fiche détaillée">${nom}</button>${
        aEmail ? "" : `<span class="sans-email" title="Pas d'adresse : cet intervenant ne reçoit pas les relances">pas d'e-mail</span>`}</td>
      <td>${d.total}</td>
      <td>${d.problemes}</td>
      <td style="white-space:nowrap"><span class="taux-badge ${classeTaux(d.taux)}">${d.taux} %</span>${badgeEvolution(d.intervenant)}</td>
      <td>${d.manquees}</td>
      <td>${d.partiels}</td>
      <td>${d.courtes}</td>
      <td>${d.longues}</td>
      <td><input type="email" class="email-input${aEmail ? "" : " vide"}" data-nom="${nom}" value="${escapeHtml(emails[d.intervenant] || "")}"
                 placeholder="adresse e-mail"
                 style="min-width:210px;border:1px solid var(--border);border-radius:8px;padding:6px 9px;font-size:13px;font-family:inherit" /></td>
      <td style="text-align:center"><input type="checkbox" class="exclu-input" data-nom="${nom}"
                 ${exclus.has(d.intervenant) ? "checked" : ""} title="Ne jamais envoyer de relance à cet intervenant" /></td>
      <td style="white-space:nowrap">
        <button class="btn-statut" data-nom="${nom}" data-statut="stagiaire" title="Stagiaire : n'a pas à badger, retiré du classement et des relances">Stagiaire</button>
        <button class="btn-statut" data-nom="${nom}" data-statut="archive" title="Ne fait plus partie de l'entreprise : retiré du classement et des relances">Archiver</button>
      </td>
    </tr>`;
  }).join("");

  tbody.querySelectorAll("[data-fiche]").forEach(b =>
    b.addEventListener("click", () => ouvrirFiche(b.dataset.fiche)));
  tbody.querySelectorAll(".email-input").forEach(el =>
    el.addEventListener("change", () => enregistrerEmail(el)));
  tbody.querySelectorAll(".exclu-input").forEach(el =>
    el.addEventListener("change", () => enregistrerExclusion(el)));
  brancherBoutonsStatut(tbody);
}

function afficherMisDeCote() {
  const section = document.getElementById("cote-section");
  if (!misDeCote.length) { section.style.display = "none"; return; }
  section.style.display = "";
  const nbA = misDeCote.filter(d => d.statut === "archive").length;
  const nbS = misDeCote.length - nbA;
  document.getElementById("cote-count").textContent =
    `${nbA} archivé${nbA > 1 ? "s" : ""} · ${nbS} stagiaire${nbS > 1 ? "s" : ""}`;
  const body = document.getElementById("cote-body");
  body.innerHTML = misDeCote
    .slice().sort((a, b) => a.statut.localeCompare(b.statut) || a.intervenant.localeCompare(b.intervenant))
    .map(d => {
      const nom = escapeHtml(d.intervenant);
      const autre = d.statut === "archive" ? "stagiaire" : "archive";
      return `<tr>
        <td>${nom}</td>
        <td><span class="statut-badge statut-${d.statut}">${d.statut === "archive" ? "Archivé" : "Stagiaire"}</span></td>
        <td>${d.total}</td>
        <td>${d.manquees}</td>
        <td style="white-space:nowrap">
          <button class="btn-statut" data-nom="${nom}" data-statut="">Réactiver</button>
          <button class="btn-statut" data-nom="${nom}" data-statut="${autre}">${autre === "archive" ? "Archiver" : "Stagiaire"}</button>
        </td>
      </tr>`;
    }).join("");
  brancherBoutonsStatut(body);
}

function brancherBoutonsStatut(racine) {
  racine.querySelectorAll(".btn-statut").forEach(b =>
    b.addEventListener("click", () => changerStatut(b.dataset.nom, b.dataset.statut, b)));
}

async function changerStatut(intervenant, statut, bouton) {
  const libelle = { archive: "archiver", stagiaire: "marquer comme stagiaire", "": "réactiver" }[statut];
  if (!confirm(`Voulez-vous ${libelle} ${intervenant} ?`)) return;
  bouton.disabled = true;
  try {
    const r = await fetch("/api/intervenant_statut", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ intervenant, statut }),
    });
    if (!r.ok) throw new Error(r.status);
    charger();
  } catch (e) {
    bouton.disabled = false;
    alert("Le changement n'a pas pu être enregistré.");
  }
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
    el.classList.remove("vide");
    el.closest("tr").querySelector(".sans-email")?.remove();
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
