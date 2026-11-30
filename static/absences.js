const COULEURS = ["#1B2A6B", "#E4572E", "#F3A712", "#29A19C", "#8E5EA2", "#4E79A7", "#B07AA1", "#76B7B2", "#9C755F", "#BAB0AC"];
const MOIS_FR = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
let charts = {};
let filtresCharges = false;

function esc(s){
  return (s ?? "").toString().replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}
function moisFr(m){ const [a, n] = m.split("-"); return `${MOIS_FR[+n - 1]} ${a}`; }
function estRefus(m){ return /refus/i.test(m); }
function pct(n, total){ return total ? (Math.round(1000 * n / total) / 10).toString().replace(".", ",") + " %" : "0 %"; }
function couleur(motifs, m){ return COULEURS[Math.max(0, motifs.indexOf(m)) % COULEURS.length]; }

function dessiner(id, config){
  if (charts[id]) charts[id].destroy();
  charts[id] = new Chart(document.getElementById(id), config);
}

async function charger(){
  showLoading(true);
  try {
    const p = new URLSearchParams();
    const mois = document.getElementById("f-mois").value;
    const interv = document.getElementById("f-interv").value;
    if (mois) p.set("mois", mois);
    if (interv) p.set("intervenant", interv);
    const d = await (await fetch("/api/absences?" + p)).json();
    remplirFiltres(d);
    afficherStatut(d);
    afficherVraies(d.ximi);
    afficherProbables(d.probables, d.seuil_probables);
  } finally { showLoading(false); }
}

function remplirFiltres(d){
  if (filtresCharges) return;
  const fm = document.getElementById("f-mois");
  d.mois_disponibles.forEach(m => fm.insertAdjacentHTML("beforeend", `<option value="${m}">${moisFr(m)}</option>`));
  const fi = document.getElementById("f-interv");
  d.intervenants.forEach(i => fi.insertAdjacentHTML("beforeend", `<option value="${esc(i)}">${esc(i)}</option>`));
  filtresCharges = true;
}

function afficherStatut(d){
  const el = document.getElementById("ximi-statut");
  let txt;
  if (d.acces_ximi === "ok") txt = "✅ Lecture automatique des absences dans Ximi : active.";
  else if (d.acces_ximi === "refuse") txt = "⏳ Lecture automatique dans Ximi : pas encore autorisée par Xelya. En attendant, importez les plannings PDF.";
  else if (d.acces_ximi === "erreur") txt = "⚠️ Lecture automatique dans Ximi : erreur (" + esc(d.erreur_ximi) + ").";
  else txt = "Lecture automatique dans Ximi : pas encore testée.";
  txt += ` · ${d.nb_absences_csv} absence${d.nb_absences_csv > 1 ? "s" : ""} importée${d.nb_absences_csv > 1 ? "s" : ""} par fichier.`;
  el.textContent = txt;
}

function afficherVraies(x){
  const vide = !x.liste.length;
  document.getElementById("vraies-vide").style.display = vide ? "" : "none";
  document.getElementById("vraies-contenu").style.display = vide ? "none" : "";
  if (vide) return;

  // Refus d'intervention : toujours affiché, avec son pourcentage
  const motifsRefus = x.motifs.filter(estRefus);
  const joursRefus = motifsRefus.reduce((t, m) => t + x.par_motif[m], 0);
  const carte = (label, val, coul) => `<div class="kpi-card"><div class="label">${esc(label)}</div><div class="value" style="color:${coul}">${val}</div><div class="pct">${pct(val, x.total_jours)} des jours d'absence</div></div>`;
  document.getElementById("vraies-kpi").innerHTML =
    `<div class="kpi-card"><div class="label">Jours d'absence</div><div class="value">${x.total_jours}</div></div>` +
    x.motifs.filter(m => !estRefus(m)).slice(0, 2).map(m => carte(m, x.par_motif[m], couleur(x.motifs, m))).join("") +
    carte("Refus d'intervention", joursRefus, motifsRefus.length ? couleur(x.motifs, motifsRefus[0]) : "var(--text-muted)");

  dessiner("chart-mois", {
    type: "bar",
    data: {
      labels: x.par_mois.map(r => moisFr(r.mois)),
      datasets: x.motifs.map(m => ({ label: m, backgroundColor: couleur(x.motifs, m), data: x.par_mois.map(r => r.par_motif[m] || 0) })),
    },
    options: { responsive: true, scales: { x: { stacked: true }, y: { stacked: true, beginAtZero: true, title: { display: true, text: "jours" } } } },
  });
  dessiner("chart-motifs", {
    type: "doughnut",
    data: { labels: x.motifs, datasets: [{ data: x.motifs.map(m => x.par_motif[m]), backgroundColor: x.motifs.map(m => couleur(x.motifs, m)) }] },
    options: { responsive: true, plugins: { legend: { position: "bottom" } } },
  });

  document.getElementById("vraies-count").textContent = `${x.par_intervenant.length} intervenant${x.par_intervenant.length > 1 ? "s" : ""}`;
  document.getElementById("vraies-interv-head").innerHTML =
    `<tr><th>Intervenant</th><th>Total jours</th>${x.motifs.map(m => `<th>${esc(m)}</th>`).join("")}<th>% refus d'intervention</th></tr>`;
  document.getElementById("vraies-interv-body").innerHTML = x.par_intervenant.map(r => {
    const refus = motifsRefus.reduce((t, m) => t + (r.par_motif[m] || 0), 0);
    return `<tr><td><strong>${esc(r.intervenant)}</strong></td><td>${r.jours}</td>${x.motifs.map(m => `<td>${r.par_motif[m] || ""}</td>`).join("")}<td>${pct(refus, r.jours)}</td></tr>`;
  }).join("");
  document.getElementById("vraies-liste").innerHTML = x.liste.map(a =>
    `<tr><td>${esc(a.intervenant)}</td><td>${a.debut}</td><td>${a.fin}</td><td>${a.jours}</td><td>${esc(a.motif)}</td></tr>`).join("");
}

function afficherProbables(p, seuil){
  document.getElementById("probables-explication").textContent =
    `Journées où l'intervenant avait au moins ${seuil} interventions prévues et n'en a badgé aucune. ` +
    `C'est une estimation : un oubli de téléphone toute la journée apparaît aussi ici, et une absence prévue à l'avance (interventions retirées du planning) n'y apparaît pas.`;
  dessiner("chart-probables", {
    type: "bar",
    data: { labels: p.par_mois.map(r => moisFr(r.mois)), datasets: [{ label: "Jours", backgroundColor: "#BAB0AC", data: p.par_mois.map(r => r.jours) }] },
    options: { responsive: true, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true } } },
  });
  document.getElementById("probables-interv").innerHTML = p.par_intervenant.length
    ? p.par_intervenant.map(r => `<tr><td>${esc(r.intervenant)}</td><td>${r.jours}</td></tr>`).join("")
    : `<tr><td colspan="2" class="empty-state">Aucune</td></tr>`;
  document.getElementById("probables-count").textContent = `${p.liste.length} journée${p.liste.length > 1 ? "s" : ""}`;
  document.getElementById("probables-liste").innerHTML = p.liste.length
    ? p.liste.map(a => `<tr><td>${esc(a.intervenant)}</td><td>${a.debut}</td><td>${a.prevues}</td></tr>`).join("")
    : `<tr><td colspan="3" class="empty-state">Aucune</td></tr>`;
}

function afficherResultat(r){
  return r.erreur
    ? `❌ <strong>${esc(r.fichier)}</strong> : ${esc(r.erreur)}`
    : `✅ <strong>${esc(r.fichier)}</strong> : ${r.lignes_importees} jour(s) d'absence importé(s)` +
      (r.lignes_ignorees ? `, ${r.lignes_ignorees} ligne(s) ignorée(s) (nom ou date manquant)` : "") +
      `<br><span style="color:var(--text-muted)">Lu : ${Object.entries(r.colonnes_utilisees || {}).map(([k, v]) => `${k} = « ${esc(v)} »`).join(", ")}</span>`;
}

async function envoyer(url, options, fichier){
  const rep = await fetch(url, options);
  const brut = await rep.text();
  try { return JSON.parse(brut).resultats || []; }
  catch (e) { return [{ fichier, erreur: `le serveur a répondu une erreur (code ${rep.status}) : ${brut.slice(0, 300)}` }]; }
}

async function importer(){
  const input = document.getElementById("csv-file");
  const out = document.getElementById("import-result");
  if (!input.files.length){ out.textContent = "Choisissez d'abord un ou plusieurs fichiers (PDF ou CSV)."; return; }
  showLoading(true);
  const lignes = [];
  try {
    for (const f of [...input.files]){
      out.innerHTML = lignes.concat([`Lecture de ${esc(f.name)}…`]).join("<br>");
      let resultats;
      if (f.name.toLowerCase().endsWith(".pdf")){
        try {
          const pdfjs = await chargerPdfjs();
          const trouvees = await lirePlanningPdf(pdfjs, await f.arrayBuffer());
          resultats = await envoyer("/api/absences/import_pdf_lu", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ fichier: f.name, absences: trouvees }),
          }, f.name);
        } catch (e) {
          resultats = [{ fichier: f.name, erreur: "lecture du PDF impossible : " + e.message }];
        }
      } else {
        const fd = new FormData();
        fd.append("file", f);
        resultats = await envoyer("/api/absences/import", { method: "POST", body: fd }, f.name);
      }
      resultats.forEach(r => lignes.push(afficherResultat(r)));
    }
    out.innerHTML = lignes.join("<br>");
    input.value = "";
    filtresCharges = false;
    resetFiltres();
  } finally { showLoading(false); }
  charger();
}

function resetFiltres(){
  document.getElementById("f-mois").innerHTML = `<option value="">Tous les mois</option>`;
  document.getElementById("f-interv").innerHTML = `<option value="">Tous les intervenants</option>`;
}

async function supprimerCsv(){
  if (!confirm("Effacer toutes les absences importées ?")) return;
  await fetch("/api/absences/supprimer_csv", { method: "POST" });
  filtresCharges = false;
  resetFiltres();
  document.getElementById("import-result").textContent = "Absences importées effacées.";
  charger();
}

document.getElementById("f-mois").onchange = charger;
document.getElementById("f-interv").onchange = charger;
document.getElementById("btn-import").onclick = importer;
document.getElementById("btn-suppr-csv").onclick = supprimerCsv;

// Essaie la lecture automatique dans Ximi (au plus toutes les 6 h), puis affiche.
fetch("/api/absences/sync?si_besoin=1", { method: "POST" }).catch(() => {}).finally(charger);
