"""Relève les sondages du premier tour sur Wikipédia et met à jour sondages.json.

Moyenne du dernier sondage de chaque institut connu, sur 21 jours
(30 puis 45 jours s'il y a moins de 4 instituts).
Au moindre doute, le programme s'arrête en erreur et garde les anciens chiffres.
"""
import datetime as dt, json, re, sys, unicodedata, urllib.request
from html.parser import HTMLParser

URL = "https://fr.wikipedia.org/wiki/Liste_de_sondages_sur_l%27%C3%A9lection_pr%C3%A9sidentielle_fran%C3%A7aise_de_2027"
FIN = dt.date(2027, 4, 10)  # veille du premier tour : plus aucune mise à jour
JOURS = (21, 30, 45)
INSTITUTS = ["BVA", "Cluster17", "CSA", "Elabe", "Harris", "Ifop", "Ipsos", "Kantar", "Odoxa", "OpinionWay", "Verian", "Viavoice", "YouGov"]
PROFILS = ["Nathalie Arthaud", "Gabriel Attal", "Delphine Batho", "Nicolas Dupont-Aignan", "Raphaël Glucksmann", "Marine Le Pen", "David Lisnard", "Jean-Luc Mélenchon", "Édouard Philippe", "Bruno Retailleau", "Fabien Roussel", "Dominique de Villepin", "Éric Zemmour"]
NOMS = {n.split(" ", 1)[1].removeprefix("de "): n for n in PROFILS}
MOIS = ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre", "octobre", "novembre", "decembre"]


def simple(s):
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


class Page(HTMLParser):
    """Garde les titres et les tableaux, dans l'ordre de la page."""
    def __init__(self):
        super().__init__()
        self.blocs, self.titre, self.table, self.cell, self.muet = [], None, None, None, []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("sup", "style", "script"):
            self.muet.append(tag)
        elif tag in ("h2", "h3", "h4", "h5"):
            self.titre = [tag, ""]
        elif tag == "table":
            self.table = []
        elif self.table is not None and tag == "tr":
            self.table.append([])
        elif self.table and tag in ("td", "th"):
            n = lambda k: int(re.sub(r"\D", "", a.get(k) or "") or 1)
            self.cell = {"t": "", "r": n("rowspan"), "c": n("colspan"), "th": tag == "th"}
            self.table[-1].append(self.cell)
        elif tag == "br" and self.cell:
            self.cell["t"] += " "

    def handle_endtag(self, tag):
        if self.muet and tag == self.muet[-1]:
            self.muet.pop()
        elif self.titre and tag == self.titre[0]:
            self.blocs.append(("titre", self.titre[0], self.titre[1].strip()))
            self.titre = None
        elif tag in ("td", "th"):
            self.cell = None
        elif tag == "table" and self.table is not None:
            self.blocs.append(("table", None, self.table))
            self.table = None

    def handle_data(self, d):
        if self.muet:
            return
        if self.titre:
            self.titre[1] += d
        elif self.cell:
            self.cell["t"] += d


def grille(table):
    """Déplie les cellules fusionnées."""
    out, reste = [], {}
    for tr in table:
        ligne, x, cells = [], 0, list(tr)
        while cells or x in reste:
            if x in reste:
                c, n = reste.pop(x)
                if n > 1:
                    reste[x] = (c, n - 1)
                ligne.append(c); x += 1
                continue
            c = cells.pop(0)
            for _ in range(c["c"]):
                if c["r"] > 1:
                    reste[x] = (c, c["r"] - 1)
                ligne.append(c); x += 1
        out.append(ligne)
    return out


def nombre(t):
    m = re.fullmatch(r"<?\s*(\d+(?:[.,]\d+)?)\s*%?", t.strip())
    return float(m[1].replace(",", ".")) if m else None


def date_fin(t, annee):
    m = re.findall(r"(\d{1,2})(?:er)?\s+(" + "|".join(MOIS) + r")", simple(t))
    return dt.date(annee, MOIS.index(m[-1][1]) + 1, int(m[-1][0])) if m else None


def date_debut(t, fin):
    m = re.search(r"(\d{1,2})(?:er)?(?:\s+(" + "|".join(MOIS) + r"))?", simple(t))
    mois = MOIS.index(m[2]) + 1 if m[2] else fin.month
    return dt.date(fin.year - (mois > fin.month), mois, int(m[1]))


def lire(html):
    p = Page(); p.feed(html)
    dans, annee, sondages = False, None, {}
    for genre, niveau, x in p.blocs:
        if genre == "titre":
            if niveau == "h2":
                dans = "premier tour" in x.lower()
            m = re.search(r"\b(20\d\d)\b", x)
            annee = int(m[1]) if m else None
            continue
        if not dans or not annee:
            continue
        g = grille(x)
        if not g or len(g[0]) < 8 or "Sondeur" not in g[0][0]["t"]:
            continue
        tetes = [re.sub(r"\s*\(.*", "", c["t"], flags=re.S).strip() for c in g[0]]
        for l in g[1:]:
            if len(l) != len(tetes) or l[0]["th"]:
                continue
            inst = next((i for i in INSTITUTS if i.lower() in l[0]["t"].lower().replace(" ", "")), None)
            try:
                fin = date_fin(l[1]["t"], annee)
            except ValueError:
                fin = None
            if not inst or not fin:
                continue
            vals = {tetes[k]: nombre(l[k]["t"]) for k in range(3, len(l))}
            vals = {k: v for k, v in vals.items() if v is not None}
            if not 90 <= sum(vals.values()) <= 106:
                continue
            # une seule hypothèse par sondage : celle qui teste le plus de candidats
            cle = (inst, fin)
            if cle not in sondages or len(vals) > len(sondages[cle][1]):
                sondages[cle] = (date_debut(l[1]["t"], fin), vals)
    return sondages


def calcul(sondages, jour):
    for jours in JOURS:
        dernier = {}
        for (inst, fin), (debut, vals) in sondages.items():
            if jour - dt.timedelta(jours) <= fin <= jour and (inst not in dernier or fin > dernier[inst][0]):
                dernier[inst] = (fin, debut, vals)
        if len(dernier) >= 4:
            break
    if len(dernier) < 3:
        sys.exit(f"Trop peu de sondages récents ({len(dernier)}) : chiffres inchangés.")
    moy = {}
    for nom in {k for d in dernier.values() for k in d[2]}:
        v = [d[2][nom] for d in dernier.values() if nom in d[2]]
        if len(v) * 2 > len(dernier):  # testé par plus de la moitié des instituts
            moy[nom] = sum(v) / len(v)
    ordre = sorted(moy, key=lambda n: -moy[n])
    cinq = ordre[:5]
    connus = [n for n in ordre if n in NOMS][:5]  # toujours 5 candidats classables
    if len(connus) < 5:
        sys.exit(f"Noms non reconnus ({ordre}) : chiffres inchangés.")
    return {
        "du": min(d[1] for d in dernier.values()).isoformat(),
        "au": max(d[0] for d in dernier.values()).isoformat(),
        "instituts": sorted(dernier),
        "candidats": [[NOMS[n], int(moy[n] + .5)] for n in connus],
        "sans_profil": [n for n in cinq if n not in NOMS],
    }


def main():
    jour = dt.date.today()
    if jour >= FIN:
        print("Premier tour atteint : plus de mise à jour."); return
    req = urllib.request.Request(URL, headers={"User-Agent": "sondages-maj/1.0"})
    html = urllib.request.urlopen(req, timeout=40).read().decode("utf-8")
    new = calcul(lire(html), jour)
    try:
        old = json.load(open("sondages.json", encoding="utf-8"))
    except FileNotFoundError:
        old = None
    if old:
        if new["au"] < old["au"]:
            sys.exit("Sondages plus anciens que ceux du site : chiffres inchangés.")
        avant = dict(old["candidats"])
        for n, v in new["candidats"]:
            if n in avant and abs(v - avant[n]) > 8:
                sys.exit(f"Écart suspect pour {n} ({avant[n]} % puis {v} %) : chiffres inchangés.")
    json.dump(new, open("sondages.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(new, ensure_ascii=False))


if __name__ == "__main__":
    main()
