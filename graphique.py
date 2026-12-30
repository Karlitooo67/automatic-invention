"""Images des alertes : une grande carte pour une action, une liste pour plusieurs."""
import io

FOND, CARTE, ENCRE, GRIS, GRILLE = "#1a1a19", "#242423", "#ffffff", "#c3c2b7", "#3a3a38"
VERT, ROUGE, JAUNE, BLEU = "#0ca30c", "#d03b3b", "#fab219", "#3987e5"
EFFETS = {"hausse": (VERT, "▲  Plutôt favorable"), "baisse": (ROUGE, "▼  Plutôt défavorable"),
          "incertain": (JAUNE, "●  Effet incertain")}


def nb(x, decimales=2, signe=False):
    return f"{x:{'+' if signe else ''}.{decimales}f}".replace(".", ",")


def pastille(fig, x, y, texte, couleur, taille, aligne="right"):
    # Texte clair, couleur portee par le cadre : lisible aussi pour un daltonien grace au symbole.
    fig.text(x, y, texte, color=ENCRE, fontsize=taille, ha=aligne, va="center", weight="bold",
             bbox={"boxstyle": "round,pad=0.45,rounding_size=0.6", "fc": couleur + "40", "ec": couleur, "lw": 2})


def variation(dp):
    return ("▲ " if dp > 0 else "▼ " if dp < 0 else "") + nb(dp, 1, True) + " %", VERT if dp > 0 else ROUGE if dp < 0 else GRIS


def en_png(fig, plt):
    tampon = io.BytesIO()
    fig.savefig(tampon, format="png", facecolor=fig.get_facecolor())
    plt.close(fig)
    return tampon.getvalue()


def dessiner(actions):
    """actions : liste de {symbole, nom, cours, niveaux, reperes, effet}. Renvoie un PNG, ou None."""
    actions = [a for a in actions if a["cours"] and a["cours"].get("c")]
    if not actions:
        return None
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.family"] = "DejaVu Sans"
    if len(actions) == 1 and actions[0]["niveaux"]:
        return (carte_position if actions[0].get("position") else carte)(actions[0], plt)
    return liste(actions[:6], plt)


def legende(actions):
    m = next((a["cours"]["moment"] for a in actions if a["cours"].get("moment")), "")
    if "clôture" in m:
        return f"Bourse de New York fermée : cours {m}"
    return "Cours de New York, variation du jour"


def carte(a, plt):
    prix, dp, courbe = a["cours"]["c"], a["cours"]["dp"], a["niveaux"]["courbe"]
    fig = plt.figure(figsize=(10, 6.4), dpi=100, facecolor=FOND)
    fig.text(0.04, 0.925, a["nom"], color=ENCRE, fontsize=27, weight="bold", va="center")
    texte, couleur = variation(dp)
    t = fig.text(0.04, 0.815, f"{nb(prix)} $", color=ENCRE, fontsize=36, weight="bold", va="center")
    largeur = t.get_window_extent(fig.canvas.get_renderer()).x1 / 1000
    pastille(fig, largeur + 0.04, 0.815, texte, couleur, 20, "left")
    fig.text(0.04, 0.735, legende([a]), color=GRIS, fontsize=15, va="center")
    if a.get("effet") in EFFETS:
        c, mot = EFFETS[a["effet"]]
        fig.text(0.955, 0.93, "Effet probable (avis de l'IA)", color=GRIS, fontsize=15, ha="right", va="center")
        pastille(fig, 0.945, 0.83, mot, c, 20)

    ax = fig.add_axes([0.04, 0.09, 0.66, 0.58], facecolor=FOND)
    y = [v for _, v in courbe] + [prix]
    x = range(len(y))
    ax.plot(x, y, color=BLEU, lw=3, solid_capstyle="round", solid_joinstyle="round", zorder=3)
    ax.plot([len(y) - 1], [prix], "o", ms=13, color=BLEU, mec=FOND, mew=2.5, zorder=5, clip_on=False)
    lignes = [(prix, "Cours", BLEU)] + [(v, n, {"Résistance": ROUGE, "Support": VERT}[n]) for n, v in a["reperes"]]
    bas, haut = min(y + [l[0] for l in lignes]), max(y + [l[0] for l in lignes])
    marge = (haut - bas) * 0.08 or 1
    ax.set_ylim(bas - marge, haut + marge)
    ax.set_xlim(0, len(y) - 1)
    # Etiquettes a droite, ecartees si elles se touchent
    pas = (haut - bas + 2 * marge) * 0.21
    places = sorted(lignes, key=lambda l: l[0])
    ys = ecarter([l[0] for l in places], pas, bas - marge / 2, haut + marge / 2)
    for (v, nom, c), yy in zip(places, ys):
        if nom != "Cours":
            ax.axhline(v, color=c, lw=2.2, ls=(0, (5, 3)), zorder=2)
        ax.annotate("", xy=(1.0, v), xytext=(1.05, yy), xycoords=("axes fraction", "data"),
                    textcoords=("axes fraction", "data"), arrowprops={"arrowstyle": "-", "color": c, "lw": 2})
        ecart = "" if nom == "Cours" else f"  ({nb((v / prix - 1) * 100, 1, True)} %)"
        ax.annotate(f"{nom}{ecart}", xy=(1.065, yy), xycoords=("axes fraction", "data"), xytext=(0, 3),
                    textcoords="offset points", color=GRIS, fontsize=16, va="bottom", annotation_clip=False)
        ax.annotate(f"{nb(v)} $", xy=(1.065, yy), xycoords=("axes fraction", "data"), xytext=(0, 1),
                    textcoords="offset points", color=ENCRE, fontsize=20, weight="bold", va="top", annotation_clip=False)
    axe_mois(ax, courbe)
    return en_png(fig, plt)


def carte_position(a, plt):
    """Graphique d'une position : entree, TP (objectif), SL (seuil de perte), et le cours depuis.
    position : {prix, tp, sl, jour (AAAA-MM-JJ, New York), gain, sens, sortie}"""
    p, prix, dp = a["position"], a["cours"]["c"], a["cours"]["dp"]
    complete = a["niveaux"]["courbe"]
    depuis = sum(d >= p["jour"] for d, _ in complete)
    courbe = complete[-max(45, min(len(complete), depuis + 20)):]
    n = len(courbe)
    fig = plt.figure(figsize=(10, 8.2), dpi=100, facecolor=FOND)
    fig.text(0.04, 0.94, a["nom"], color=ENCRE, fontsize=27, weight="bold", va="center")
    texte, couleur = variation(dp)
    t = fig.text(0.04, 0.855, f"{nb(prix)} $", color=ENCRE, fontsize=36, weight="bold", va="center")
    pastille(fig, t.get_window_extent(fig.canvas.get_renderer()).x1 / 1000 + 0.04, 0.855, texte, couleur, 20, "left")
    fig.text(0.04, 0.79, legende([a]), color=GRIS, fontsize=15, va="center")
    fig.text(0.955, 0.943, "Dans ton sens, depuis l'entrée", color=GRIS, fontsize=15, ha="right", va="center")
    texte, couleur = variation(p["gain"])
    pastille(fig, 0.945, 0.865, nb(p["gain"], 2, True) + " %", couleur, 22)
    if p["sens"] == "baisse":
        fig.text(0.04, 0.025, "Niveaux du cours de l'action, pas du prix de ton dérivé.", color=GRIS, fontsize=15, va="center")

    ax = fig.add_axes([0.04, 0.125, 0.68, 0.62], facecolor=FOND)
    # Entree a sa date ; le jour meme, le cours actuel est dessine juste apres.
    entree = next((i for i, (d, _) in enumerate(courbe) if d >= p["jour"]), n)
    ici = n + (1.5 if entree == n else 0)
    x, y = list(range(n)) + [ici], [v for _, v in courbe] + [prix]
    if entree == n:
        x.insert(n, n)
        y.insert(n, p["prix"])
    fin = ici + n * 0.3
    lignes = [(p["tp"], "TP · objectif", VERT), (p["prix"], "Entrée", ENCRE), (p["sl"], "SL · seuil de perte", ROUGE),
              (prix, "Sortie" if p.get("sortie") else "Cours", BLEU)] + [(v, nom, GRIS) for nom, v in a["reperes"]]
    bas, haut = min(y + [l[0] for l in lignes]), max(y + [l[0] for l in lignes])
    marge = (haut - bas) * 0.06 or 1
    ax.set_ylim(bas - marge, haut + marge)
    ax.set_xlim(0, fin)
    for v, c in ((p["tp"], VERT), (p["sl"], ROUGE)):
        ax.fill_between([entree, fin], p["prix"], v, color=c, alpha=0.22, lw=0, zorder=1)
        ax.plot([entree, fin], [v, v], color=c, lw=3.5, zorder=4, solid_capstyle="butt")
    ax.plot([entree, fin], [p["prix"]] * 2, color=ENCRE, lw=2.5, zorder=4, solid_capstyle="butt")
    for _, v in a["reperes"]:
        ax.axhline(v, color=GRIS, lw=1.5, ls=(0, (2, 4)), alpha=0.7, zorder=2)
    ax.plot(x, y, color=BLEU, lw=3, solid_capstyle="round", solid_joinstyle="round", zorder=5)
    ax.plot([ici], [prix], "o", ms=13, color=BLEU, mec=FOND, mew=2.5, zorder=7)
    ax.plot([entree], [p["prix"]], "D", ms=12, color=ENCRE, mec=FOND, mew=2.5, zorder=6)
    places = sorted(lignes, key=lambda l: l[0])
    ys = ecarter([l[0] for l in places], (haut - bas + 2 * marge) * 0.158, bas, haut)
    for (v, nom, c), yy in zip(places, ys):
        repere = c == GRIS
        ax.annotate("", xy=(1.0, v), xytext=(1.05, yy), xycoords=("axes fraction", "data"),
                    textcoords=("axes fraction", "data"), arrowprops={"arrowstyle": "-", "color": c, "lw": 1.5 if repere else 2.5})
        ax.annotate(nom, xy=(1.065, yy), xycoords=("axes fraction", "data"), xytext=(0, 3),
                    textcoords="offset points", color=GRIS, fontsize=15, va="bottom", annotation_clip=False)
        ax.annotate(f"{nb(v)} $", xy=(1.065, yy), xycoords=("axes fraction", "data"), xytext=(0, 1), textcoords="offset points",
                    color=GRIS if repere else ENCRE, fontsize=16 if repere else 20, weight="normal" if repere else "bold",
                    va="top", annotation_clip=False)
    axe_mois(ax, courbe)
    return en_png(fig, plt)


def ecarter(ys, pas, bas, haut):
    """Ecarte des etiquettes triees pour qu'elles ne se touchent pas."""
    for _ in range(300):
        for i in range(len(ys) - 1):
            if ys[i + 1] - ys[i] < pas:
                d = (pas - ys[i + 1] + ys[i]) / 2
                ys[i] -= d
                ys[i + 1] += d
        dep_bas, dep_haut = max(0, bas - ys[0]), max(0, ys[-1] - haut)
        ys = [v + dep_bas - dep_haut for v in ys]
    return ys


def axe_mois(ax, courbe):
    mois = "janv. févr. mars avr. mai juin juil. août sept. oct. nov. déc.".split()
    debuts = [i for i in range(1, len(courbe)) if courbe[i][0][5:7] != courbe[i - 1][0][5:7]]
    ax.set_xticks(debuts, [mois[int(courbe[i][0][5:7]) - 1] for i in debuts])
    ax.tick_params(axis="x", colors=GRIS, labelsize=16, length=0, pad=8)
    ax.set_yticks([])
    for cote in ax.spines.values():
        cote.set_visible(False)
    ax.spines["bottom"].set(visible=True, color=GRILLE, linewidth=1.5)


def liste(actions, plt):
    n = len(actions)
    total = 1.45 * n + 0.65
    fig = plt.figure(figsize=(10, total), dpi=100, facecolor=FOND)
    fig.text(0.02, 1 - 0.32 / total, legende(actions), color=GRIS, fontsize=16, va="center")
    for i, a in enumerate(actions):
        c = a["cours"]
        milieu = (total - 0.55 - 1.45 * (i + 0.5)) / total
        fond = fig.add_axes([0.015, milieu - 0.64 / total, 0.97, 1.28 / total], facecolor=CARTE)
        fond.set(xticks=[], yticks=[])
        couleur, mot = EFFETS.get(a.get("effet"), (GRILLE, None))
        for s in fond.spines.values():
            s.set_visible(False)
        fond.axvspan(0, 0.012, color=couleur)
        fond.set_xlim(0, 1)
        d = 0.24 / total
        fig.text(0.045, milieu + d, a["nom_court"], color=ENCRE, fontsize=20, weight="bold", va="center")
        fig.text(0.045, milieu - d, (mot or a["symbole"]), color=GRIS, fontsize=16, va="center")
        if a["niveaux"]:
            ax = fig.add_axes([0.47, milieu - 0.4 / total, 0.25, 0.8 / total], facecolor=CARTE)
            y = [v for _, v in a["niveaux"]["courbe"]] + [c["c"]]
            ax.plot(y, color=BLEU, lw=2.5)
            ax.plot([len(y) - 1], [c["c"]], "o", ms=8, color=BLEU, clip_on=False)
            ax.axis("off")
        texte, couleur = variation(c["dp"])
        fig.text(0.96, milieu + d, f"{nb(c['c'])} $", color=ENCRE, fontsize=20, weight="bold", ha="right", va="center")
        fig.text(0.96, milieu - d, texte, color=ENCRE, fontsize=17, weight="bold", ha="right", va="center",
                 bbox={"boxstyle": "round,pad=0.25,rounding_size=0.4", "fc": couleur + "55", "ec": "none"})
    return en_png(fig, plt)
