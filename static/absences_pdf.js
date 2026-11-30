// absences_pdf.js — Lecture des plannings PDF Ximi directement dans le navigateur.
// (Le pare-feu de Vercel refuse l'envoi de fichiers PDF au serveur : on lit donc
// le PDF ici et on n'envoie au serveur que la liste des absences trouvées.)
//
// Une page du PDF = un intervenant et un mois. Les absences sont écrites dans la
// case du jour, ex. « Maladieavecmaintien-Justifiée: ».

const PDFJS_URL = "https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/build/pdf.min.mjs";
const PDFJS_WORKER = "https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/build/pdf.worker.min.mjs";

const MOIS_PDF = { janvier: 1, fevrier: 2, mars: 3, avril: 4, mai: 5, juin: 6, juillet: 7,
                   aout: 8, septembre: 9, octobre: 10, novembre: 11, decembre: 12 };
const RE_TITRE_PDF = /Planning\s+Interventions\s*-\s*([A-Za-zÀ-ÿ]+)\s+(\d{4})/i;
const RE_JOUR_PDF = /^\d{2}$/;
const RE_ABSENCE_PDF = /^([^\d].*?)-([A-Za-zÀ-ÿ ]+?)\s*:\s*$/;

function sansAccent(s){ return (s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase(); }

// Lit un PDF (ArrayBuffer) avec pdf.js et retourne [{intervenant, jour:"AAAA-MM-JJ", motif, justif}]
async function lirePlanningPdf(pdfjs, donnees){
  const doc = await pdfjs.getDocument({ data: donnees }).promise;
  const trouves = [];
  let mois = null, annee = null, intervenant = "";

  for (let p = 1; p <= doc.numPages; p++){
    const page = await doc.getPage(p);
    const hauteur = page.getViewport({ scale: 1 }).height;
    const contenu = await page.getTextContent();
    const mots = contenu.items
      .filter(it => it.str && it.str.trim())
      .map(it => ({ texte: it.str.trim(), x: it.transform[4], y: hauteur - it.transform[5] }));

    const titre = mots.find(m => RE_TITRE_PDF.test(m.texte));
    if (titre){
      const t = titre.texte.match(RE_TITRE_PDF);
      mois = MOIS_PDF[sansAccent(t[1])] || null;
      annee = parseInt(t[2], 10);
      // le nom de l'intervenant est juste sous le titre, à droite
      const sous = mots.filter(m => m.y > titre.y + 5 && m.y < titre.y + 45 && !m.texte.startsWith("Date"))
                       .sort((a, b) => a.y - b.y);
      intervenant = sous.length ? sous[0].texte : "";
    }
    if (!mois || !annee || !intervenant) continue;

    const jours = mots.filter(m => RE_JOUR_PDF.test(m.texte) && m.x > 40);
    if (!jours.length) continue;

    for (const m of mots){
      const r = m.texte.match(RE_ABSENCE_PDF);
      if (!r || /^\d{1,2}:\d{2}/.test(m.texte)) continue;
      // case = numéro de jour de la même rangée (le plus proche au-dessus) et de la même colonne
      const auDessus = jours.filter(j => j.y <= m.y + 1);
      if (!auDessus.length) continue;
      const rangee = Math.max(...auDessus.map(j => j.y));
      const candidats = auDessus.filter(j => Math.abs(j.y - rangee) < 2 && j.x <= m.x + 5);
      if (!candidats.length) continue;
      const num = parseInt(candidats.reduce((a, b) => (b.x > a.x ? b : a)).texte, 10);
      const d = new Date(Date.UTC(annee, mois - 1, num));
      if (d.getUTCMonth() !== mois - 1) continue;
      trouves.push({
        intervenant,
        jour: d.toISOString().slice(0, 10),
        motif: r[1].trim(),
        justif: r[2].trim(),
      });
    }
  }
  return trouves;
}

let _pdfjs = null;
async function chargerPdfjs(){
  if (_pdfjs) return _pdfjs;
  _pdfjs = await import(PDFJS_URL);
  _pdfjs.GlobalWorkerOptions.workerSrc = PDFJS_WORKER;
  return _pdfjs;
}

if (typeof module !== "undefined") module.exports = { lirePlanningPdf };
