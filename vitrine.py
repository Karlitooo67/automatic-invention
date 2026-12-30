"""La vitrine du serveur : agenda, tableau de bord, briefing, pronostics et journal de chaque membre.

Appele par alertes.py. Une panne ici ne bloque jamais les alertes.
Pour couper une partie, dans config.json : "modules": {"pronostics": false}
Pour ajouter un rendez-vous : "evenements": [{"date": "2027-02-01", "heure": "15:00", "titre": "..."}] (heure de Paris)
"""
import io
import json
import math
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import graphique as G

PARIS, NY = ZoneInfo("Europe/Paris"), ZoneInfo("America/New_York")
JOURS = "lundi mardi mercredi jeudi vendredi samedi dimanche".split()
MOIS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()
VERT, ROUGE, JAUNE, BLEU, GRIS = 0x0CA30C, 0xD03B3B, 0xFAB219, 0x3987E5, 0x80848E
PAS_CONSEIL = "Information automatique, pas un conseil en investissement."

# ---------- Calendrier officiel (Fed, BCE, BLS, NYSE), releve le 30 decembre 2026. A completer chaque annee. ----------
FIN_CALENDRIER = date(2027, 12, 31)
OFFICIEL = {
    "emploi": ("08:30", NY, "Emploi américain", "Un chiffre loin des attentes fait souvent bouger tout le marché.",
               "2027-01-08 2027-02-05 2027-03-05 2027-04-02 2027-05-07 2027-06-04 2027-07-02 2027-08-06 2027-09-03 2027-10-08 2027-11-05 2027-12-03"),
    "inflation": ("08:30", NY, "Inflation américaine (CPI)", "Plus haute que prévu : les taux peuvent rester élevés, ce que la Bourse n'aime pas.",
                  "2027-01-13 2027-02-11 2027-03-10 2027-04-13 2027-05-12 2027-06-10 2027-07-14 2027-08-11 2027-09-14 2027-10-14 2027-11-10 2027-12-10"),
    "fed": ("14:00", NY, "Décision de la Fed sur les taux", "Le rendez-vous le plus suivi. Conférence de presse une demi-heure après.",
            "2027-01-27 2027-03-17 2027-04-28 2027-06-09 2027-07-28 2027-09-15 2027-11-17"),
    "bce": ("14:15", PARIS, "Décision de la BCE sur les taux", "Compte surtout pour les actions européennes et l'euro.",
            "2027-02-04 2027-03-18 2027-04-29 2027-06-10 2027-07-22 2027-09-09 2027-10-28 2027-12-16"),
}
FERMETURES = {"2027-01-01": "Jour de l'An", "2027-01-18": "Martin Luther King Day", "2027-02-15": "Washington's Birthday", "2027-03-26": "Vendredi saint",
              "2027-05-31": "Memorial Day", "2027-06-18": "Juneteenth", "2027-07-05": "Fête nationale", "2027-09-06": "Labor Day",
              "2027-11-25": "Thanksgiving", "2027-12-24": "Noël"}
FERMETURE_AVANCEE = {"2027-11-26"}  # 13 h a New York
TYPES = {"fed": ("🏛️", "#9887ef"), "bce": ("🇪🇺", "#338ced"), "inflation": ("🛒", "#e76624"), "emploi": ("👷", "#d28e05"),
         "resultats": ("📊", "#00a888"), "ferme": ("🌙", "#80848e"), "perso": ("📌", "#e24d8b")}
SECTEURS = {"Puces": "NVDA TSM ASML INTC AMD AVGO", "Automobile": "TSLA STLA", "Aérien et défense": "BA LMT DAL", "Énergie": "XOM TTE FRO",
            "Tech et internet": "BABA PLTR AAPL MSFT GOOGL AMZN META", "Finance": "JPM COIN", "Santé": "UNH NVO"}

# ---------- Salons : cle -> (nom a reconnaitre, nom si le bot le cree, tout le monde peut ecrire ?) ----------
CATEGORIE = (r"\bQG\b", "🏠 LE QG")
SALONS = {"agenda": (r"agenda", "📅-agenda", False), "tableau": (r"tableau.?de.?bord", "📊-tableau-de-bord", False),
          "briefing": (r"briefing", "☀️-briefing", False), "pronostics": (r"pronostic", "🎯-pronostics", False),
          "discussion": (r"discussion|g[ée]n[ée]ral", "💬-discussion", True)}
HAUT, BAS = "🟢", "🔴"

MOTS = [
    ("Action", "Une petite part d'une entreprise. Si l'entreprise prend de la valeur, ta part aussi, et inversement."),
    ("Résistance", "Un prix que le cours a déjà eu du mal à dépasser. Rien ne garantit qu'il bloquera encore."),
    ("Support", "Un prix où le cours a déjà rebondi. S'il casse, la baisse peut s'accélérer."),
    ("Stop loss (SL)", "Le prix où tu décides à l'avance de couper ta perte. En cas de chute brutale, la vente peut se faire plus bas."),
    ("Take profit (TP)", "Le prix où tu décides à l'avance d'encaisser ton gain."),
    ("Levier", "Il multiplie les mouvements. Avec un levier 5, une baisse de 10 % de l'action coûte environ 50 % de ta mise."),
    ("Produit dérivé", "Un produit dont le prix dépend d'un autre, comme une action. Il peut perdre toute sa valeur très vite."),
    ("Volatilité", "L'ampleur des mouvements d'un cours. Très volatil : ça monte et ça descend fort."),
    ("Résultats trimestriels", "Tous les trois mois, l'entreprise publie ses ventes et ses bénéfices. Le cours peut bouger fort ce jour-là."),
    ("Consensus", "La moyenne des prévisions des analystes. La Bourse réagit surtout à l'écart avec ce chiffre."),
    ("Prévisions (guidance)", "Ce que l'entreprise annonce pour la suite. Elles comptent souvent plus que les résultats passés."),
    ("Dividende", "Une part des bénéfices versée aux actionnaires. L'entreprise peut le réduire ou le supprimer."),
    ("PER", "Le prix de l'action divisé par le bénéfice par action. Élevé : le marché attend beaucoup de croissance."),
    ("Capitalisation", "Le prix de toutes les actions réunies, donc la valeur de l'entreprise en Bourse."),
    ("Indice", "Un panier d'actions qui résume un marché, comme le CAC 40 ou le S&P 500."),
    ("ETF", "Un fonds coté qui copie souvent un indice. Il permet d'acheter beaucoup d'entreprises d'un coup."),
    ("Diversifier", "Ne pas tout miser au même endroit. Si une action chute, les autres peuvent limiter les dégâts."),
    ("Spread", "L'écart entre le prix d'achat et le prix de vente. C'est un coût caché à chaque aller-retour."),
    ("Volume", "Le nombre d'actions échangées. Un mouvement avec beaucoup de volume est souvent jugé plus solide."),
    ("Taux directeurs", "Les taux fixés par les banques centrales. Quand ils montent, le crédit coûte plus cher et la Bourse souffre souvent."),
    ("Inflation", "La hausse générale des prix. Trop forte, elle pousse les banques centrales à monter les taux."),
    ("Marché haussier", "Une période où les cours montent durablement. Son symbole est le taureau (bull)."),
    ("Marché baissier", "Souvent défini comme une chute d'au moins 20 % depuis un sommet. Son symbole est l'ours (bear)."),
    ("FOMO", "La peur de rater une hausse. Elle fait souvent acheter trop tard et trop cher."),
    ("Ordre à cours limité", "Tu fixes le prix maximum d'achat ou minimum de vente. L'ordre peut ne jamais passer."),
    ("Ordre au marché", "Il s'exécute tout de suite, au prix disponible. Ce prix peut te surprendre si ça bouge vite."),
    ("ISIN", "Le code unique d'une action, à 12 caractères. Il évite de se tromper d'entreprise dans ton appli."),
    ("Gap", "Un saut du cours entre la clôture et l'ouverture suivante, souvent après une nouvelle de la nuit."),
    ("Plus-value latente", "Un gain sur le papier : tant que tu n'as pas vendu, il peut disparaître."),
    ("Rachat d'actions", "L'entreprise rachète ses propres actions. Chaque part restante pèse un peu plus lourd."),
]


# ---------- Outils ----------
def jour_fr(d, court=False):
    return f"{JOURS[d.weekday()][:3] + '.' if court else JOURS[d.weekday()].capitalize()} {'1er' if d.day == 1 else d.day} {MOIS[d.month - 1]}"


def pct(x, decimales=1):
    return f"{x:+.{decimales}f} %".replace(".", ",")


def pluriel(n, mot):
    return f"{n} {mot}{'s' if n > 1 else ''}"


def bourse_ouverte(d):
    """La Bourse de New York ouvre-t-elle ce jour-la ?"""
    return d.weekday() < 5 and d.isoformat() not in FERMETURES


def fermeture(d):
    return 13 if d.isoformat() in FERMETURE_AVANCEE else 16


# ---------- Agenda ----------
def rendez_vous(config, resultats, noms, debut, fin):
    """[{jour (date de Paris), heure, type, titre, detail, s}], du plus proche au plus lointain."""
    liste = []
    for genre, (heure, zone, titre, detail, dates) in OFFICIEL.items():
        for d in dates.split():
            quand = datetime.fromisoformat(f"{d}T{heure}").replace(tzinfo=zone).astimezone(PARIS)
            liste.append({"jour": quand.date(), "heure": f"{quand.hour} h {quand.minute:02d}", "type": genre, "titre": titre, "detail": detail})
    for d, nom in FERMETURES.items():
        liste.append({"jour": date.fromisoformat(d), "heure": "", "type": "ferme", "titre": "Bourse de New York fermée", "detail": nom})
    for r in resultats:
        if r["s"] in noms:
            moment = {"bmo": "avant l'ouverture", "amc": "après la clôture"}.get(r.get("h"), "heure non précisée")
            liste.append({"jour": date.fromisoformat(r["d"]), "heure": moment, "type": "resultats", "s": r["s"], "eps": r.get("eps"),
                          "titre": f"Résultats de {noms[r['s']]}", "detail": ""})
    for e in config.get("evenements", []):
        try:
            liste.append({"jour": date.fromisoformat(e["date"]), "heure": e.get("heure", "").replace(":", " h "), "type": "perso",
                          "titre": str(e["titre"])[:80], "detail": str(e.get("detail", ""))[:120]})
        except (KeyError, ValueError, TypeError, AttributeError):
            print("Un rendez-vous de config.json est mal écrit : ignoré.")
    return sorted((e for e in liste if debut <= e["jour"] <= fin), key=lambda e: (e["jour"], e["type"] == "resultats", e["heure"]))


def ligne(e, detail=False):
    return f"{TYPES[e['type']][0]} **{e['titre']}**" + (f", {e['heure']}" if e["heure"] else "") + (f"\n> {e['detail']}" if detail and e["detail"] else "")


def champs_agenda(liste, aujourdhui, maximum=10):
    champs = []
    for d in sorted({e["jour"] for e in liste})[:maximum]:
        n = (d - aujourdhui).days
        delai = "aujourd'hui" if n == 0 else "demain" if n == 1 else f"dans {n} jours"
        champs.append({"name": f"{jour_fr(d)} · {delai}", "value": "\n".join(ligne(e, True) for e in liste if e["jour"] == d)[:500], "inline": False})
    return champs


def lire_resultats(A, V, config, cle, aujourdhui, maintenant):
    """Dates de publication des entreprises suivies, relues une fois par jour."""
    memo = V.setdefault("resultats", {"jour": "", "essai": 0, "liste": []})
    if not cle or memo["jour"] == aujourdhui.isoformat() or maintenant - memo["essai"] < 3600:
        return memo["liste"]
    memo["essai"] = int(maintenant)
    trouves, lus = {}, 0
    for e in config["entreprises"]:
        try:
            r = A.finnhub(f"/calendar/earnings?symbol={e['symbole']}&from={aujourdhui}&to={aujourdhui + timedelta(days=30)}", cle)
            lignes = r["earningsCalendar"] or []
            for x in lignes:
                if x.get("symbol") == e["symbole"]:
                    date.fromisoformat(x["date"])
                    trouves[(x["symbol"], x["date"])] = {"s": x["symbol"], "d": x["date"], "h": x.get("hour") or "", "eps": x.get("epsEstimate")}
            lus += 1
        except (A.ErreurSource, KeyError, TypeError, ValueError, AttributeError):
            continue
    if lus * 2 >= len(config["entreprises"]):
        memo.update(jour=aujourdhui.isoformat(), liste=list(trouves.values()))
    print(f"Dates de résultats : {lus} entreprises lues, {len(trouves)} dates trouvées.")
    return memo["liste"]


# ---------- Images ----------
def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.family"] = "DejaVu Sans"
    return plt


def image_calendrier(liste, aujourdhui, noms):
    """Trois semaines, du lundi au vendredi."""
    plt = _plt()
    from matplotlib.patches import FancyBboxPatch
    lundi = aujourdhui - timedelta(days=aujourdhui.weekday()) + timedelta(days=7 if aujourdhui.weekday() > 4 else 0)
    fig = plt.figure(figsize=(11, 7.6), dpi=100, facecolor=G.FOND)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set(xlim=(0, 11), ylim=(0, 7.6))
    ax.axis("off")
    courts = {"fed": "Taux Fed", "bce": "Taux BCE", "inflation": "Inflation US", "emploi": "Emploi US", "ferme": "NY fermée"}
    for c in range(5):
        ax.text(0.2 + 2.13 * c + 1.03, 7.3, JOURS[c].capitalize(), color=G.GRIS, fontsize=15, ha="center", va="center")
    for s in range(3):
        for c in range(5):
            d = lundi + timedelta(days=7 * s + c)
            x, y = 0.2 + 2.13 * c, 4.72 - 2.33 * s
            passe, ici = d < aujourdhui, d == aujourdhui
            ax.add_patch(FancyBboxPatch((x + 0.06, y + 0.06), 1.94, 2.12, boxstyle="round,pad=0.04,rounding_size=0.1", fc=G.CARTE,
                                        ec=G.ENCRE if ici else G.CARTE, lw=2.5, alpha=0.45 if passe else 1))
            ax.text(x + 0.16, y + 1.94, f"{'1er' if d.day == 1 else d.day} {MOIS[d.month - 1][:4]}{'.' if len(MOIS[d.month - 1]) > 4 else ''}",
                    color=G.GRIS if passe else G.ENCRE, fontsize=14, weight="bold", va="center")
            jour = [e for e in liste if e["jour"] == d]
            montres = jour if len(jour) <= 4 else jour[:3]
            for i, e in enumerate(montres):
                yy, couleur = y + 1.5 - 0.41 * i, TYPES[e["type"]][1]
                ax.add_patch(FancyBboxPatch((x + 0.14, yy - 0.13), 1.78, 0.26, boxstyle="round,pad=0.03,rounding_size=0.06", fc=couleur + "55", ec="none"))
                ax.add_patch(plt.Rectangle((x + 0.11, yy - 0.16), 0.06, 0.32, fc=couleur, ec="none"))
                texte = courts.get(e["type"]) or (noms[e["s"]] if e.get("s") else e["titre"])
                ax.text(x + 0.25, yy, texte if len(texte) <= 15 else texte[:14] + "…", color=G.ENCRE, fontsize=12.5, va="center")
            if len(jour) > 4:
                ax.text(x + 0.25, y + 1.5 - 0.41 * 3, f"+ {len(jour) - 3} autres", color=G.GRIS, fontsize=12.5, va="center")
    return G.en_png(fig, plt)


def melange(fond, couleur, force):
    a, b = ([int(h[i:i + 2], 16) for i in (1, 3, 5)] for h in (fond, couleur))
    return "#" + "".join(f"{round(p + (q - p) * force):02x}" for p, q in zip(a, b))


def image_chaleur(cours, noms, legende):
    """Une case par action, de la plus forte hausse a la plus forte baisse."""
    plt = _plt()
    from matplotlib.patches import FancyBboxPatch
    actions = sorted(((s, q["dp"]) for s, q in cours.items() if s in noms and q.get("c")), key=lambda a: -a[1])[:36]
    if not actions:
        return None
    colonnes = 6 if len(actions) > 8 else 4
    rangs = math.ceil(len(actions) / colonnes)
    h = 1.45 * rangs + 0.75
    fig = plt.figure(figsize=(11, h), dpi=100, facecolor=G.FOND)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set(xlim=(0, 11), ylim=(0, h))
    ax.axis("off")
    ax.text(0.2, h - 0.36, legende, color=G.GRIS, fontsize=15, va="center")
    l = 10.6 / colonnes
    for i, (s, dp) in enumerate(actions):
        x, y = 0.2 + l * (i % colonnes), h - 0.72 - 1.45 * (i // colonnes + 1) + 0.05
        force = 0 if abs(dp) < 0.05 else min(1, 0.25 + abs(dp) / 4 * 0.75)
        ax.add_patch(FancyBboxPatch((x + 0.07, y + 0.07), l - 0.14, 1.31, boxstyle="round,pad=0,rounding_size=0.1", ec="none",
                                    fc=melange("#3a3a38", "#0a8a0a" if dp > 0 else "#c43232", force)))
        nom = noms[s]
        ax.text(x + l / 2, y + 0.98, nom if len(nom) <= 16 else nom[:15] + "…", color=G.ENCRE, fontsize=17 if colonnes < 6 else 13 if len(nom) < 13 else 11.5, ha="center", va="center")
        ax.text(x + l / 2, y + 0.5, G.variation(dp)[0], color=G.ENCRE, fontsize=17, weight="bold", ha="center", va="center")
    return G.en_png(fig, plt)


def image_camemberts(camemberts):
    """camemberts : [(titre, centre, sous le centre, [(nom, valeur, couleur)])], trois au plus."""
    plt = _plt()
    n = len(camemberts)
    lignes = max(len(c[3]) for c in camemberts)
    h = 4.45 + 0.42 * max(lignes, 1)
    fig = plt.figure(figsize=(4 * n, h), dpi=100, facecolor=G.FOND)
    for i, (titre, centre, sous, parts) in enumerate(camemberts):
        parts = [p for p in parts if p[1] > 0]
        total = sum(p[1] for p in parts)
        fig.text((i + 0.5) / n, 1 - 0.38 / h, titre, color=G.ENCRE, fontsize=17, weight="bold", ha="center", va="center")
        ax = fig.add_axes([(i + 0.09) / n, 1 - 4.05 / h, 0.82 / n, 3.28 / h])
        ax.pie([p[1] for p in parts] or [1], colors=[p[2] for p in parts] or [G.GRILLE], startangle=90, counterclock=False,
               wedgeprops={"width": 0.34, "edgecolor": G.FOND, "linewidth": 3 if len(parts) > 1 else 0})
        ax.text(0, 0.1, centre, color=G.ENCRE, fontsize=27, weight="bold", ha="center", va="center")
        ax.text(0, -0.24, sous, color=G.GRIS, fontsize=13, ha="center", va="center")
        for k, (nom, valeur, couleur) in enumerate(parts):
            y = 1 - (4.35 + 0.42 * k) / h
            fig.text((i + 0.09) / n, y, "■", color=couleur, fontsize=17, va="center")
            fig.text((i + 0.165) / n, y, nom, color=G.ENCRE, fontsize=13.5, va="center")
            fig.text((i + 0.93) / n, y, f"{valeur}  ({100 * valeur / total:.0f} %)", color=G.GRIS, fontsize=13.5, ha="right", va="center")
    return G.en_png(fig, plt)


def image_barres(titre, valeurs, note=""):
    """valeurs : [(nom, %)]. Barres vertes a droite de zero, rouges a gauche."""
    plt = _plt()
    valeurs = valeurs[:15]
    n = len(valeurs)
    h = 0.62 * n + 1.2
    fig = plt.figure(figsize=(11, h), dpi=100, facecolor=G.FOND)
    fig.text(0.025, 1 - 0.36 / h, titre, color=G.ENCRE, fontsize=18, weight="bold", va="center")
    if note:
        fig.text(0.975, 1 - 0.36 / h, note, color=G.GRIS, fontsize=13, ha="right", va="center")
    ax = fig.add_axes([0.3, 0.2 / h, 0.6, 1 - 0.95 / h], facecolor=G.FOND)
    borne = max([abs(v) for _, v in valeurs] + [0.5]) * 1.28
    ax.set(xlim=(-borne, borne), ylim=(n - 0.5, -0.5), xticks=[], yticks=[])
    for i, (nom, v) in enumerate(valeurs):
        ax.barh(i, v, height=0.56, color=G.VERT if v > 0 else G.ROUGE, zorder=3)
        ax.annotate(pct(v), (v, i), xytext=(8 if v >= 0 else -8, 0), textcoords="offset points", color=G.ENCRE, fontsize=15, weight="bold",
                    ha="left" if v >= 0 else "right", va="center")
        fig.text(0.025, 0.2 / h + (1 - 0.95 / h) * (1 - (i + 0.5) / n), nom[:26], color=G.ENCRE, fontsize=15, va="center")
    ax.axvline(0, color=G.GRIS, lw=1.5, zorder=4)
    for c in ax.spines.values():
        c.set_visible(False)
    return G.en_png(fig, plt)


# ---------- Tableau de bord ----------
def camembert_humeur(cours, noms):
    dps = [q["dp"] for s, q in cours.items() if s in noms and q.get("c")]
    h, b = sum(d >= 0.2 for d in dps), sum(d <= -0.2 for d in dps)
    return ("Humeur du jour", f"{h}/{len(dps)}", "en hausse", [("En hausse", h, G.VERT), ("Stables", len(dps) - h - b, "#80848e"), ("En baisse", b, G.ROUGE)])


COURTS = {"Résultats et prévisions": "Résultats", "Politique et réglementation": "Politique", "Choc sur l'entreprise": "Chocs", "Justice et enquêtes": "Justice",
          "Vie de l'entreprise": "Entreprises", "Mouvement de l'action": "Forts mouvements", "Conflit et géopolitique": "Géopolitique",
          "Droits de douane et commerce": "Commerce", "Banques centrales et économie": "Économie", "Puces et technologie": "Puces et tech",
          "Santé et prix des médicaments": "Santé"}


def camembert_alertes(etat):
    compte = {}
    for a in etat["envoyees"]:
        compte[a["categorie"]] = compte.get(a["categorie"], 0) + 1
    classes = sorted(compte.items(), key=lambda c: (-c[1], c[0]))
    if len(classes) > 5:
        classes = classes[:4] + [("Autres", sum(v for _, v in classes[4:]))]
    couleurs = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b"]
    parts = [(COURTS.get(n, n if len(n) <= 19 else n[:18] + "…"), v, "#80848e" if n == "Autres" else couleurs[i]) for i, (n, v) in enumerate(classes)]
    return ("Sujets des alertes", str(sum(compte.values())), "en 2 jours", parts)


def camembert_ia(etat):
    v = [a["j1"] for a in etat["avis"] if a.get("j1") is not None]
    bons = sum(x > 0 for x in v)
    return ("L'IA voit-elle juste ?", f"{100 * bons / len(v):.0f} %" if v else "–", "après 1 jour" if v else "pas encore mesuré",
            [("Bons avis", bons, G.VERT), ("Mauvais avis", len(v) - bons, G.ROUGE)])


def secteurs(cours, noms):
    moyennes = []
    for nom, symboles in SECTEURS.items():
        v = [cours[s]["dp"] for s in symboles.split() if s in cours and s in noms and cours[s].get("c")]
        if v:
            moyennes.append((nom, sum(v) / len(v)))
    return sorted(moyennes, key=lambda m: -m[1])


def legende(cours):
    m = next((q["moment"] for q in cours.values() if q.get("moment")), "")
    return f"Bourse de New York fermée : cours {m}" if "clôture" in m else "En direct de New York, variation du jour"


def plus_suivies(prive):
    """Affiche seulement si au moins 3 personnes suivent la meme action : personne n'est reconnaissable."""
    gens = {}
    for x in prive["positions"]:
        gens.setdefault(x["s"], set()).add(x.get("u"))
    return sorted(((s, len(g)) for s, g in gens.items() if len(g) >= 3), key=lambda a: -a[1])[:5]


def blocs_tableau(cours, etat, prive, noms, prochains, aujourdhui, maintenant):
    champs = []
    if prochains:
        champs.append({"name": "⏰ Prochains rendez-vous", "inline": False,
                       "value": "\n".join(f"{jour_fr(e['jour'], True)} · {ligne(e)}" for e in prochains[:3])})
    suivies = plus_suivies(prive)
    if suivies:
        champs.append({"name": "👥 Les plus suivies ici", "inline": False, "value": "\n".join(f"**{noms[s]}** : {n} membres" for s, n in suivies)})
    mesures = sum(a.get("j1") is not None for a in etat["avis"])
    texte = f"🔄 Mis à jour <t:{int(maintenant)}:R>. Ce message se rafraîchit tout seul."
    if mesures < 30:
        texte += f"\n🤖 Réussite de l'IA : {mesures} avis mesuré{'s' if mesures > 1 else ''}, trop peu pour conclure (il en faut au moins 30)."
    titre = {"title": "📊 Tableau de bord", "description": texte, "color": BLEU, "fields": champs}
    return [(titre, image_chaleur(cours, noms, legende(cours))),
            ({"color": BLEU, "title": "🍩 En un coup d'œil"}, image_camemberts([camembert_humeur(cours, noms), camembert_alertes(etat), camembert_ia(etat)])),
            ({"color": BLEU, "title": "🏭 Secteurs", "footer": {"text": "Moyenne des actions suivies de chaque secteur. " + PAS_CONSEIL}},
             image_barres("Secteurs, variation du jour", secteurs(cours, noms)))]


# ---------- Briefing ----------
def nouvelles(etat, noms, depuis, maximum=4):
    vues, lignes = set(), []
    for a in sorted((a for a in etat["avis"] if a["ts"] >= depuis), key=lambda a: -a["note"]):
        if a["titre"] in vues or a["s"] not in noms:
            continue
        vues.add(a["titre"])
        lignes.append(f"{HAUT if a['sens'] == 'hausse' else BAS} **{noms[a['s']]}** : {a['titre'][:140]}")
    return "\n".join(lignes[:maximum])


def bloc_matin(etat, noms, liste, aujourdhui, maintenant):
    jour, suite = [e for e in liste if e["jour"] == aujourdhui], [e for e in liste if 0 < (e["jour"] - aujourdhui).days <= 7]
    mot, sens = MOTS[aujourdhui.toordinal() % len(MOTS)]
    champs = [{"name": "📅 Aujourd'hui", "inline": False, "value": "\n".join(ligne(e, True) for e in jour)[:1000] or "Aucun grand rendez-vous prévu."}]
    if suite:
        champs.append({"name": "🗓️ Les 7 prochains jours", "inline": False, "value": "\n".join(f"{jour_fr(e['jour'], True)} · {ligne(e)}" for e in suite[:6])[:1000]})
    info = nouvelles(etat, noms, maintenant - (64 if aujourdhui.weekday() == 0 else 14) * 3600)
    if info:
        champs.append({"name": "🌙 Depuis hier soir" if aujourdhui.weekday() else "🌙 Depuis vendredi soir", "value": info[:1000], "inline": False})
    champs.append({"name": f"📚 Le mot du jour : {mot}", "value": sens, "inline": False})
    ferme = not bourse_ouverte(aujourdhui)
    return {"title": f"☀️ Briefing du {jour_fr(aujourdhui).lower()}", "color": JAUNE, "fields": champs, "footer": {"text": PAS_CONSEIL},
            "description": "New York est fermée aujourd'hui." if ferme else "New York ouvre à " + "{0.hour} h {0.minute:02d}, heure de Paris.".format(
                datetime(aujourdhui.year, aujourdhui.month, aujourdhui.day, 9, 30, tzinfo=NY).astimezone(PARIS))}


def bloc_soir(cours, etat, noms, marche, liste, jour, maintenant):
    actions = sorted(((s, q["dp"]) for s, q in cours.items() if s in noms and q.get("c")), key=lambda a: -a[1])
    ligne_action = lambda a: f"**{noms[a[0]]}** {pct(a[1])}"
    hausses, baisses = [a for a in actions if a[1] > 0][:3], [a for a in actions[::-1] if a[1] < 0][:3]
    champs = [{"name": "📈 Plus fortes hausses", "value": "\n".join(map(ligne_action, hausses)) or "Aucune", "inline": True},
              {"name": "📉 Plus fortes baisses", "value": "\n".join(map(ligne_action, baisses)) or "Aucune", "inline": True}]
    info = nouvelles(etat, noms, maintenant - 14 * 3600, 3)
    if info:
        champs.append({"name": "📰 Ce qui a marqué la journée", "value": info[:1000], "inline": False})
    suite = [e for e in liste if e["jour"] > jour][:3]
    if suite:
        champs.append({"name": "⏰ À venir", "value": "\n".join(f"{jour_fr(e['jour'], True)} · {ligne(e)}" for e in suite), "inline": False})
    moyenne = sum(a[1] for a in actions) / len(actions)
    texte = f"En moyenne, nos {len(actions)} actions finissent à **{pct(moyenne)}**."
    if marche and isinstance(marche.get("dp"), (int, float)):
        texte += f"\nLe marché américain (S&P 500) : **{pct(marche['dp'])}**."
    return {"title": f"🌙 Bilan du {jour_fr(jour).lower()}", "description": texte, "color": VERT if moyenne > 0 else ROUGE, "fields": champs,
            "footer": {"text": PAS_CONSEIL}}


# ---------- Pronostics ----------
def bloc_question(nom, s, q):
    return {"title": f"🎯 {nom} finira-t-elle la journée en hausse ou en baisse ?", "color": JAUNE,
            "description": f"{HAUT} en hausse\n{BAS} en baisse\n\nClique avant l'ouverture de New York (15 h 30 le plus souvent). "
                           "Résultat ce soir, après la clôture.", "fields": [{"name": "Dernier cours", "value": f"{q['c']:.2f} $".replace(".", ","), "inline": True}],
            "footer": {"text": f"{s} · Un jeu, sans argent et sans lot. Pas un conseil."}}


def bloc_resultat(nom, dp, votes, scores):
    bon = "h" if dp > 0 else "b"
    gagnants, total = len(votes[bon]), len(votes["h"]) + len(votes["b"])
    rangs = sorted(scores.values(), key=lambda j: (-j["bons"], j["total"], j["nom"]))[:10]
    return {"title": f"🏁 {nom} finit en {'hausse' if dp > 0 else 'baisse'} : {pct(dp, 2)}", "color": VERT if dp > 0 else ROUGE,
            "description": f"**{gagnants} sur {total}** {'avait' if gagnants <= 1 else 'avaient'} vu juste.", "footer": {"text": "Un jeu, sans argent et sans lot."},
            "fields": [{"name": "🏆 Classement du mois", "inline": False, "value": "\n".join(
                f"{['🥇', '🥈', '🥉'][i] if i < 3 else f'{i + 1}.'} **{j['nom'][:40]}** : {j['bons']} sur {j['total']}" for i, j in enumerate(rangs))[:1000]}]}


def pronostics(A, V, salon, cours, noms, ny, jeton):
    jour = ny.date().isoformat()
    p = V.get("prono")
    heure = ny.hour + ny.minute / 60
    if not bourse_ouverte(ny.date()):
        return
    if 8 <= heure < 9.4 and (not p or p["jour"] != jour):
        possibles = [s for s in noms if cours.get(s, {}).get("c")]
        if not possibles:
            return
        s = possibles[ny.date().toordinal() % len(possibles)]
        message = A.envoyer_blocs(A.adresse_salon(salon), [(bloc_question(noms[s], s, cours[s]), None)])
        if message:
            V["prono"] = {"jour": jour, "s": s, "salon": salon, "id": message["id"]}
            A.poser(salon, message["id"], [HAUT, BAS], jeton)
            V["prono"]["emojis"] = True
        return
    if not p or p["jour"] != jour or p.get("fini"):
        return
    if not p.get("emojis") and heure < 9.5:  # Discord avait refuse : nouvel essai
        A.poser(salon, p["id"], [HAUT, BAS], jeton)
        p["emojis"] = True
    ferme = fermeture(ny.date())
    if "votes" not in p and 9.5 <= heure < ferme - 0.5:  # les clics d'apres ne comptent plus
        h, b = (A.cliqueurs(salon, p["id"], e, jeton) for e in (HAUT, BAS))
        p["votes"] = {"h": {u: n for u, n in h.items() if u not in b}, "b": {u: n for u, n in b.items() if u not in h}}
    q = cours.get(p["s"])
    if heure >= ferme + 0.15 and q and datetime.fromtimestamp(q["t"], NY) >= ny.replace(hour=ferme - 1, minute=55, second=0, microsecond=0):
        p["fini"] = True
        votes = p.get("votes")
        if not votes or not (votes["h"] or votes["b"]) or not q["dp"]:
            return
        if V.get("mois") != jour[:7]:
            V["mois"], V["scores"] = jour[:7], {}
        for camp, bon in (("h", q["dp"] > 0), ("b", q["dp"] < 0)):
            for u, nom in votes[camp].items():
                j = V["scores"].setdefault(u, {"nom": nom, "bons": 0, "total": 0})
                j.update(nom=nom, bons=j["bons"] + bon, total=j["total"] + 1)
        A.envoyer_blocs(A.adresse_salon(salon), [(bloc_resultat(noms[p["s"]], q["dp"], votes, V["scores"]), image_camemberts([
            ("Vos pronostics", str(len(votes["h"]) + len(votes["b"])), "joueurs", [("Hausse", len(votes["h"]), G.VERT), ("Baisse", len(votes["b"]), G.ROUGE)])]))])


# ---------- Journal prive de chaque membre ----------
def bloc_journal(A, positions, journal, cours, noms, maintenant):
    ouvertes = [(x, A.gain_position(x, cours[x["s"]])) for x in positions if "prix" in x and cours.get(x["s"], {}).get("c")]
    gains = [j["gain"] for j in journal]
    gagnes, perdus = [g for g in gains if g > 0], [g for g in gains if g <= 0]
    champs = []
    if gains:
        champs.append({"name": f"🏁 {pluriel(len(gains), 'position')} {'terminées' if len(gains) > 1 else 'terminée'}", "inline": False, "value":
                       f"Dans le bon sens : **{100 * len(gagnes) / len(gains):.0f} %**\n"
                       + (f"Gain moyen quand ça marche : {pct(sum(gagnes) / len(gagnes))}\n" if gagnes else "")
                       + (f"Perte moyenne quand ça rate : {pct(sum(perdus) / len(perdus))}" if perdus else "")})
        m, p = max(journal, key=lambda j: j["gain"]), min(journal, key=lambda j: j["gain"])
        if len(gains) > 1:
            champs.append({"name": "Meilleure et pire", "inline": False, "value": f"✅ {noms.get(m['s'], m['s'])} {pct(m['gain'], 2)}\n❌ {noms.get(p['s'], p['s'])} {pct(p['gain'], 2)}"})
        rendu = [j["haut"] - j["gain"] for j in journal if j.get("haut", 0) > 0]
        if len(rendu) >= 5:
            champs.append({"name": "💡 À observer", "inline": False, "value": f"En moyenne, tu sors **{sum(rendu) / len(rendu):.1f} points** sous le meilleur moment de tes positions.".replace(".", ",", 1)})
        if len(gains) < 20:
            champs.append({"name": "🧭 À savoir", "value": "Moins de 20 positions terminées : ces chiffres peuvent n'être que de la chance ou de la malchance.", "inline": False})
    verts = sum(g > 0 for _, g in ouvertes)
    ronds = [("Positions ouvertes", str(len(positions)), "en cours", [("Dans ton sens", verts, G.VERT), ("Contre toi", len(ouvertes) - verts, G.ROUGE),
                                                                   ("Pas encore de cours", len(positions) - len(ouvertes), "#80848e")]),
             ("Type de position", str(len(positions)), "en cours", [("Hausse", sum(x["sens"] == "hausse" for x in positions), "#338ced"),
                                                                  ("Baisse (dérivé)", sum(x["sens"] == "baisse" for x in positions), "#e76624")]),
             ("Positions terminées", f"{100 * len(gagnes) / len(gains):.0f} %" if gains else "–", "réussies" if gains else "aucune",
              [("Gagnées", len(gagnes), G.VERT), ("Perdues", len(perdus), G.ROUGE)])]
    blocs = [({"title": "📒 Mon journal de trading", "color": BLEU, "fields": champs,
               "description": f"🔄 Mis à jour <t:{int(maintenant)}:R>. Ce message se rafraîchit tout seul."}, image_camemberts(ronds))]
    if ouvertes:
        ouvertes.sort(key=lambda o: -o[1])
        blocs.append(({"color": BLEU, "title": "📍 Mes positions en cours"}, image_barres(
            "Depuis ton entrée, dans ton sens", [(noms[x["s"]] + (" (dérivé)" if x["sens"] == "baisse" else ""), g) for x, g in ouvertes])))
    blocs[-1][0]["footer"] = {"text": "Variations de l'action relevées par le programme. Sans frais, sans levier : ce ne sont pas tes vrais gains."}
    return blocs, [[x["s"], x["sens"], round(g, 1)] for x, g in ouvertes] + [len(positions), len(gains)]


# ---------- Messages fixes ----------
def publier(A, V, cle, salon, blocs, jeton):
    """Modifie le message sur place (sans notification), ou le cree la premiere fois."""
    ancien = V["messages"].get(cle)
    if ancien and ancien[0] == salon:
        if A.envoyer_blocs(f"{A.adresse_salon(salon)}/{ancien[1]}", blocs, "PATCH"):
            return True
        try:
            A.appel_bot("GET", f"/channels/{salon}/messages/{ancien[1]}", jeton)
            return False  # il existe encore : panne passagere
        except A.ErreurSource as e:
            if str(e) != "code 404":
                return False
    message = A.envoyer_blocs(A.adresse_salon(salon), blocs)
    if message:
        V["messages"][cle] = [message["channel_id"], message["id"]]
    return bool(message)


def droits_jeu(A, serveur, bot):
    """Pronostics : on peut cliquer sur les emojis deja poses par le bot, pas en ajouter d'autres."""
    reagir = A.DROITS["ajouter des réactions"]
    return [{"id": serveur, "type": 0, "deny": str(A.ECRIRE | reagir)}, {"id": bot, "type": 1, "allow": str(A.VOIR | A.ECRIRE | reagir)}]


def verrouiller_jeu(A, V, salon, serveur, bot, jeton):
    """Applique ces droits a un salon deja cree. Discord peut le refuser au bot : le salon est alors refait, s'il ne contient que ses messages."""
    if any(o["id"] == serveur and int(o.get("deny", 0)) & A.DROITS["ajouter des réactions"] for o in salon.get("permission_overwrites", [])):
        return
    droits = droits_jeu(A, serveur, bot)
    try:
        A.appel_bot("PATCH", f"/channels/{salon['id']}", jeton, {"permission_overwrites": droits})
        return
    except A.ErreurSource as e:
        if str(e) != "code 403":
            raise
    if V.get("prono") and not V["prono"].get("fini"):
        return  # partie en cours : on attend le resultat
    if any(m["author"]["id"] != bot for m in A.appel_bot("GET", f"/channels/{salon['id']}/messages?limit=100", jeton)):
        print("Salon pronostics non verrouillé : quelqu'un d'autre que le bot y a écrit.")
        return
    nouveau = A.appel_bot("POST", f"/guilds/{serveur}/channels", jeton, {
        "name": salon["name"], "type": 0, "parent_id": salon.get("parent_id") or V["categorie"], "permission_overwrites": droits,
        **({"position": salon["position"]} if "position" in salon else {})})["id"]
    V["salons"]["pronostics"] = nouveau
    A.appel_bot("DELETE", f"/channels/{salon['id']}", jeton)


def installer(A, prive, V, serveur, bot, actifs, jeton):
    """Cree les salons manquants, reconnait ceux qui existent."""
    existants = {c["id"]: c for c in A.appel_bot("GET", f"/guilds/{serveur}/channels", jeton)}
    reserves = {m.get(c) for m in prive["membres"].values() for c in ("suivi", "categorie")} | {x.get("salon") for x in prive["positions"]}
    import re

    def trouver(genre, motif):
        return next((i for i, c in existants.items() if c.get("type") == genre and i not in reserves and re.search(motif, c.get("name", ""), re.I)
                     and not A.est_prive(c, serveur)), None)
    if V.get("categorie") not in existants:
        V["categorie"] = trouver(4, CATEGORIE[0]) or A.appel_bot("POST", f"/guilds/{serveur}/channels", jeton, {
            "name": CATEGORIE[1], "type": 4, "position": 0, "permission_overwrites": []})["id"]
    for cle in actifs:
        motif, nom, libre = SALONS[cle]
        if V["salons"].get(cle) not in existants:
            V["salons"][cle] = trouver(0, motif)
            if not V["salons"][cle]:
                V["salons"][cle] = A.appel_bot("POST", f"/guilds/{serveur}/channels", jeton, {
                    "name": nom, "type": 0, "parent_id": V["categorie"], "permission_overwrites": [] if libre else droits_jeu(A, serveur, bot) if cle == "pronostics" else A.lecture_seule(serveur, bot)})["id"]
                if libre:
                    A.envoyer(A.adresse_salon(V["salons"][cle]), {"embeds": [{"title": "💬 Bienvenue !", "color": BLEU, "description":
                              "Ici, tout le monde peut écrire : présente-toi, commente une alerte, pose tes questions.\n\n"
                              "Merci de ne pas pousser les autres à acheter ou à vendre, et de ne jamais partager tes mots de passe ni tes comptes."}]})
    jeu = V["salons"].get("pronostics")
    if jeu in existants:
        try:
            verrouiller_jeu(A, V, existants[jeu], serveur, bot, jeton)
        except (A.ErreurSource, KeyError, TypeError) as e:
            print(f"Salon pronostics non verrouillé ({e}) : nouvel essai au prochain passage.")


def bloc_plan(prive, V):
    lien = lambda i: f"<#{i}>"
    plan, s = prive.get("plan", {}), V["salons"]
    textes = {"agenda": "les rendez-vous qui peuvent faire bouger le marché", "tableau": "le marché en images, mis à jour tout seul",
              "briefing": "l'essentiel le matin et le soir", "pronostics": "le jeu du jour, sans argent", "discussion": "pour parler entre membres"}
    alertes = [(plan.get("hausse"), "nouvelles favorables, court terme"), (prive.get("moyen"), "favorables, quelques mois"), (prive.get("long"), "favorables, plusieurs années"),
               (plan.get("baisse"), "nouvelles défavorables, produits dérivés très risqués"), (prive.get("ancien"), "nouvelles arrivées tard")]
    return {"title": "🗺️ Plan du serveur", "color": BLEU, "description": "Nouveau ici ? Commence par le tableau de bord et l'agenda.", "fields": [
        {"name": "🏠 Le QG", "value": "\n".join(f"{lien(s[c])} : {t}" for c, t in textes.items() if s.get(c)) or "–", "inline": False},
        {"name": "🔔 Les alertes", "value": "\n".join(f"{lien(i)} : {t}" for i, t in alertes if i) or "–", "inline": False},
        {"name": "🔒 Ton espace", "value": "Clique sur l'emoji sous une alerte : ton espace se crée, avec ton suivi et ton journal en images. "
                                          "Seuls toi et les administrateurs le voient.", "inline": False}],
        "footer": {"text": PAS_CONSEIL}}


# ---------- Point d'entree ----------
def animer(A, etat, prive, config, cours, marche, infos, salon_suivi, jeton, cle, maintenant, essai=False):
    """essai : test manuel sur un serveur prive, qui montre aussi un exemple de briefing, de bilan et de pronostic."""
    if not infos.get("salons") or "proprio" not in infos:
        return
    V = prive.setdefault("vitrine", {})
    for c, vide in (("salons", {}), ("messages", {}), ("signes", {}), ("rappels", []), ("journaux", {})):
        V.setdefault(c, vide)
    actifs = [c for c in SALONS if config.get("modules", {}).get(c, True)]
    serveur = next(iter(infos["salons"].values()))["serveur"]
    paris, ny = datetime.fromtimestamp(maintenant, PARIS), datetime.fromtimestamp(maintenant, NY)
    aujourdhui, heure = paris.date(), paris.hour + paris.minute / 60
    noms = {e["symbole"]: e["nom"].split(" (")[0] for e in config["entreprises"]}
    cours = {s: q for s, q in cours.items() if q.get("c")}
    V["salons"] = {c: i for c, i in V["salons"].items() if c in actifs}
    installer(A, prive, V, serveur, infos["bot"], actifs, jeton)
    salons = V["salons"]

    def etape(nom, action):
        try:
            action()
        except Exception as e:  # une partie en panne ne bloque pas les autres
            print(f"{nom} : souci ({type(e).__name__} {str(e)[:120]})")

    def si_change(nom, signe, delai, action):
        """Ne republie que si le contenu a change, et pas plus souvent que delai secondes."""
        signe = json.dumps(signe, default=str)
        avant, quand = V["signes"].get(nom, ["", 0])
        if essai or signe != avant and maintenant - quand >= delai:
            if action():
                V["signes"][nom] = [signe, int(maintenant)]

    resultats = lire_resultats(A, V, config, cle, aujourdhui, maintenant)
    liste = rendez_vous(config, resultats, noms, aujourdhui, aujourdhui + timedelta(days=45))

    def agenda():
        champs = champs_agenda(liste, aujourdhui)
        texte = "Les rendez-vous qui peuvent faire bouger le marché, à l'heure de Paris. Ce message se met à jour tout seul."
        if (FIN_CALENDRIER - aujourdhui).days < 45:
            texte += f"\n⚠️ Les dates officielles de {FIN_CALENDRIER.year + 1} restent à ajouter dans vitrine.py."
        if not V["resultats"]["jour"]:
            texte += "\n⚠️ Dates de résultats des entreprises indisponibles pour l'instant."
        bloc = {"title": "📅 Agenda des marchés", "description": texte, "color": BLEU, "fields": champs, "footer": {
            "text": "Sources : Fed, BCE, BLS, NYSE, Finnhub. Les dates de résultats sont parfois des estimations et peuvent changer."}}
        si_change("agenda", [aujourdhui, liste, salons["agenda"]], 0, lambda: publier(
            A, V, "agenda", salons["agenda"], [(bloc, image_calendrier(rendez_vous(config, resultats, noms, aujourdhui - timedelta(days=5), aujourdhui + timedelta(days=30)), aujourdhui, noms))], jeton))

    def tableau():
        signe = [max(q["t"] for q in cours.values()), len(etat["envoyees"]), sum(a.get("j1") is not None for a in etat["avis"]), aujourdhui, salons["tableau"]]
        si_change("tableau", signe, 600, lambda: publier(
            A, V, "tableau", salons["tableau"], blocs_tableau(cours, etat, prive, noms, liste, aujourdhui, maintenant), jeton))

    def exemple(salon, bloc, image=None):
        message = A.envoyer_blocs(A.adresse_salon(salon), [({**bloc, "title": "EXEMPLE : " + bloc["title"]}, image)])
        if message:
            prive.setdefault("exemples", []).append([message["channel_id"], message["id"]])
        return message

    def briefing():
        salon = salons["briefing"]
        semaine = [e for e in liste if e["jour"] <= aujourdhui + timedelta(days=7)]
        jour_ny = ny.date()
        chaleur = lambda: image_chaleur(cours, noms, legende(cours))
        if essai:
            exemple(salon, bloc_matin(etat, noms, liste, aujourdhui, maintenant))
            exemple(salon, bloc_soir(cours, etat, noms, marche, liste, jour_ny, maintenant), chaleur())
            return
        if paris.weekday() < 5 and 8.25 <= heure < 12 and V.get("matin") != aujourdhui.isoformat():
            if A.envoyer_blocs(A.adresse_salon(salon), [(bloc_matin(etat, noms, liste, aujourdhui, maintenant), None)]):
                V["matin"] = aujourdhui.isoformat()
        elif paris.weekday() == 6 and heure >= 18 and V.get("semaine") != aujourdhui.isoformat():
            bloc = {"title": "🗓️ La semaine qui vient", "color": JAUNE, "description": "" if semaine else "Aucun grand rendez-vous prévu.",
                    "fields": champs_agenda(semaine, aujourdhui), "footer": {"text": PAS_CONSEIL}}
            if A.envoyer_blocs(A.adresse_salon(salon), [(bloc, image_calendrier(liste, aujourdhui, noms))]):
                V["semaine"] = aujourdhui.isoformat()
        ferme = fermeture(jour_ny)
        a_jour = {s: q for s, q in cours.items() if datetime.fromtimestamp(q["t"], NY).date() == jour_ny}
        if bourse_ouverte(jour_ny) and ny.hour + ny.minute / 60 >= ferme + 0.15 and V.get("soir") != jour_ny.isoformat() and len(a_jour) * 2 >= len(noms):
            if A.envoyer_blocs(A.adresse_salon(salon), [(bloc_soir(a_jour, etat, noms, marche, liste, jour_ny, maintenant), chaleur())]):
                V["soir"] = jour_ny.isoformat()

    def jeu():
        if essai and cours:
            s = next(s for s in noms if s in cours)
            message = exemple(salons["pronostics"], bloc_question(noms[s], s, cours[s]))
            if message:
                A.poser(salons["pronostics"], message["id"], [HAUT, BAS], jeton)
        pronostics(A, V, salons["pronostics"], cours, noms, ny, jeton)

    def rappels():
        """La veille au soir (ou le jour meme), previent ceux qui suivent une action dont les resultats arrivent."""
        for e in liste:
            delai = (e["jour"] - aujourdhui).days
            if e["type"] != "resultats" or delai > 1 or delai == 1 and heure < 18:
                continue
            for x in prive["positions"]:
                marque = f"{x['u']}|{x['s']}|{x['sens']}|{e['jour']}"
                if x["s"] != e["s"] or marque in V["rappels"]:
                    continue
                attendu = f"\nBénéfice attendu : {e['eps']:.2f} $ par action.".replace(".", ",", 1) if isinstance(e.get("eps"), (int, float)) else ""
                bloc = {"title": f"⏰ {'Demain' if delai else 'Aujourd’hui'} : {e['titre'].lower().replace(noms[e['s']].lower(), noms[e['s']])}", "color": JAUNE,
                        "description": f"Prévu {e['heure']}.{attendu}\nLe cours peut bouger très fort, dans un sens comme dans l'autre, "
                                       "et sauter par-dessus ton SL. À toi de décider si tu gardes ta position."
                                       + ("\n⚠️ Avec un dérivé, la perte peut être totale." if x["sens"] == "baisse" else ""),
                        "footer": {"text": "Date annoncée par Finnhub, à vérifier. " + PAS_CONSEIL}}
                if A.envoyer_position(prive, x, (bloc, None), salon_suivi, infos["proprio"]):
                    V["rappels"] = (V["rappels"] + [marque])[-300:]

    def journaux():
        for u in sorted({x["u"] for x in prive["positions"]} | {j["u"] for j in prive.get("journal", [])}):
            adresse = A.sommaire(prive, {"u": u}, salon_suivi, infos["proprio"])
            if not adresse or not adresse.startswith(A.API_DISCORD + "/channels/"):
                continue
            salon = adresse[len(A.API_DISCORD):].split("/")[2]
            blocs = None

            def creer(u=u, salon=salon):
                return publier(A, V, f"journal|{u}", salon, blocs, jeton)
            siennes = [x for x in prive["positions"] if x["u"] == u]
            signe = [[x["s"], x["sens"], round(A.gain_position(x, cours[x["s"]]), 1)] for x in siennes if "prix" in x and x["s"] in cours] + [
                len(siennes), sum(j["u"] == u for j in prive.get("journal", [])), salon]
            avant, quand = V["signes"].get(f"journal|{u}", ["", 0])
            if json.dumps(signe) == avant or maintenant - quand < 600:
                continue
            blocs, _ = bloc_journal(A, siennes, [j for j in prive.get("journal", []) if j["u"] == u], cours, noms, maintenant)
            if creer():
                V["signes"][f"journal|{u}"] = [json.dumps(signe), int(maintenant)]

    def plan():
        if prive.get("guide"):
            bloc = bloc_plan(prive, V)
            si_change("plan", bloc, 0, lambda: publier(A, V, "plan", prive["guide"], [(bloc, None)], jeton))

    if "agenda" in actifs:
        etape("Agenda", agenda)
    if "tableau" in actifs and cours:
        etape("Tableau de bord", tableau)
    if "briefing" in actifs and cours:
        etape("Briefing", briefing)
    if "pronostics" in actifs:
        etape("Pronostics", jeu)
    etape("Rappels", rappels)
    if config.get("modules", {}).get("journal", True):
        etape("Journaux", journaux)
    etape("Plan du serveur", plan)
