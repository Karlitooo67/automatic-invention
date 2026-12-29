"""Alertes Discord sur l'actualite qui peut faire bouger certaines actions.

Aucune bibliotheque a installer. Reglages : config.json.
Secrets attendus : DISCORD_WEBHOOK (obligatoire), FINNHUB_KEY (actualite par entreprise).
"""
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

DOSSIER = Path(__file__).resolve().parent
CONFIG = DOSSIER / "config.json"
ETAT = DOSSIER / "etat.json"
FINNHUB = os.environ.get("FINNHUB_URL", "https://finnhub.io/api/v1")
AGENT = "AlertesActu/1.0 (usage personnel)"
PAUSE_API = float(os.environ.get("PAUSE_API", "1.1"))  # reste sous 60 appels/minute

FLUX = [
    ("Réserve fédérale (Fed)", "https://www.federalreserve.gov/feeds/press_all.xml", True),
    ("Banque centrale européenne", "https://www.ecb.europa.eu/rss/press.html", True),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_bulletins", False),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories", False),
    ("Oilprice", "https://oilprice.com/rss/main", False),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml", False),
]


def R(motif):
    return re.compile(motif, re.I)


# Articles d'opinion ou listes : jamais d'alerte.
BRUIT = R(r"stocks? to (buy|watch|own|sell)|should you (buy|sell|invest)|is it (a|too late)|"
          r"better buy|here'?s why|here'?s how much|if you('d| had)? invested|motley fool|zacks|"
          r"price prediction|top \d+|\b\d+ (best|top|reasons|stocks|things)|jim cramer|"
          r"what to (know|expect)|undervalued|overvalued|dividend stock|millionaire|"
          r"\bin (charts|maps|pictures)\b|explained")

# Evenements touchant une entreprise : (categorie, importance 3 = forte / 2 = moyenne, motif)
EVENEMENTS = [
    ("Résultats et prévisions", 3, R(
        r"profit warning|(cuts?|slash(es)?|lowers?|raises?|lifts?|hikes?|withdraws?|suspends?) "
        r"(\S+ ){0,4}(guidance|outlook|forecast)|(guidance|outlook|forecast) (cut|raised|lowered)|"
        r"(beats?|miss(es)?|tops?) (\S+ ){0,4}(estimates|expectations|forecasts?|earnings)")),
    ("Choc sur l'entreprise", 3, R(
        r"\b(crash(es|ed)?|explosion|recalls?|hack(ed)?|cyber ?attack|data breach|bankruptcy|chapter 11|"
        r"fraud|grounded|grounds|halts?|suspends?|short[- ]seller|criminal|raided|default)\b|"
        r"\b(ceo|cfo|chief executive|chairman)\b.{0,40}\b(steps? down|resigns?|ousted|fired|departs?|exits?|dies)\b|"
        r"\b(takeover|merger|to acquire|acquires|to buy|buyout|to be acquired|spin[- ]?off)\b|"
        r"\bfda\b.{0,40}\b(approv\w+|reject\w+|warn\w+)|\btrial (fails?|failure|success)")),
    ("Politique et réglementation", 3, R(
        r"\b(tariffs?|sanctions?|export (ban|controls?|curbs?|licen[cs]es?)|blacklist\w*|antitrust|"
        r"executive order|banned|bans|white house|trump|congress|beijing|pentagon|tax credits?)\b")),
    ("Justice et enquêtes", 2, R(
        r"\b(lawsuit|sues?|sued|probe|investigat\w+|subpoena|settle(s|ment)|fined?|penalty|verdict)\b")),
    ("Résultats et prévisions", 2, R(
        r"\b(earnings|quarterly|q[1-4]|revenue|deliveries|profit (rises?|falls?|jumps?|drops?))\b")),
    ("Vie de l'entreprise", 2, R(
        r"\b(layoffs?|job cuts|cuts? \S+ jobs|strike|walkout|plant clos\w+|shortage|"
        r"wins? (\S+ ){0,4}(contract|order|deal)|contract worth|buyback|stock split|share sale|"
        r"upgraded?|downgraded?)\b")),
    ("Mouvement de l'action", 2, R(
        r"\b(shares?|stock)\b.{0,30}\b(plunge|plummet|tumble|sink|slump|crater|soar|surge|jump|rocket|rall)\w*")),
]

PAYS = (r"(u\.?s\.?|america|israel|iran|russia|ukraine|china|taiwan|north korea|india|pakistan|"
        r"saudi|nato|houthis?|venezuela|cuba)")

# Evenements touchant tout un secteur : cle -> (titre, importance forte, importance moyenne, actifs en plus)
THEMES = {
    "petrole": ("Pétrole et énergie", R(
        r"hormuz|bab el[- ]mandeb|suez canal|red sea.{0,30}(attack|ship|tanker)|tankers? (seized|attacked|hit|struck)|"
        r"\bopec\+?.{0,50}(cuts?|raises?|hikes?|boosts?|agrees?|surprise|extends?|unchanged)|oil embargo|"
        r"(refinery|pipeline|oil ?field|terminal).{0,40}(attack\w*|explosion|fire|shut\w*|halt\w*|struck|hit)|"
        r"\b(oil|crude|brent|wti)\b.{0,30}\b(plunge|crash|soar|surge|spike|tumble|jump)\w*"), None,
        "pétrole Brent et WTI"),
    "guerre": ("Conflit et géopolitique", R(
        rf"\b{PAYS}\b.{{0,20}}\b(strikes|attacks|bombs|invades|launches (\S+ ){{0,3}}(attack|strikes?|missiles?|offensive|invasion|war))\b|declares? war|invasion of|"
        r"nuclear (test|strike|weapon used)|martial law|naval blockade|"
        r"(ceasefire|truce|peace deal).{0,30}(agreed|reached|signed|collapse\w*|broken|ends)"), R(
        r"\b(airstrikes?|missile (strike|attack)|troops (mass|deploy)\w*|military buildup)\b"),
        "pétrole, or, valeurs de défense européennes"),
    "puces": ("Puces et technologie", R(
        r"\b(chips?|semiconductors?|nvidia)\b.{0,60}\b(export|ban|bans|curbs?|tariffs?|restrict\w*|blacklist\w*|sanctions?)\b|"
        r"\b(export|bans?|curbs?|tariffs?|restrict\w*|sanctions?)\b.{0,60}\b(chips?|semiconductors?)\b|"
        r"\btaiwan\b.{0,40}\b(blockade|invasion|drills|quarantine)\b|\brare earths?\b.{0,40}\b(export|ban|curbs?|restrict\w*)"),
        None, "secteur des semi-conducteurs"),
    "douane": ("Droits de douane et commerce", R(
        r"\btariffs?\b.{0,60}\b(impos\w+|announc\w+|threat\w*|rais\w+|hik\w+|new|paus\w+|suspend\w*|delay\w*|"
        r"struck down|court|cuts?|remov\w+|percent)\b|\b(announces?|impos\w+|threatens?|new|raises?|pauses?|slaps?)\b.{0,40}\btariffs?\b|"
        r"\btrade (deal|war|agreement)\b"), R(r"\btariffs?\b"), "indices américains et européens"),
    "taux": ("Banques centrales et économie", R(
        r"\b(fed|fomc|federal reserve|ecb|bank of japan|boj)\b.{0,50}\b(cuts?|raises?|hikes?|holds?|leaves?|emergency|surprise)\b.{0,40}\b(rates?|basis points)\b|"
        r"\b(fomc statement|monetary policy decisions?|emergency rate)\b|"
        r"\b(cpi|inflation|pce|payrolls?|jobs report|unemployment)\b.{0,50}\b(rises?|falls?|jumps?|drops?|cools?|slows?|hotter|"
        r"surges?|unexpected\w*|surpris\w*|above|below|beats?|miss\w*)\b|"
        r"\bgovernment shutdown\b|credit rating (cut|downgrade)|market[- ]wide halt|circuit breaker"), None,
        "indices, dollar, or, bitcoin"),
    "crypto": ("Crypto", R(
        r"\b(bitcoin|crypto\w*|stablecoins?|ethereum)\b.{0,60}\b(ban|bans|bill|law|sec|crackdown|hack\w*|plunge\w*|crash\w*|"
        r"soar\w*|surge\w*|tumble\w*|reserve)\b"), None, "bitcoin"),
    "sante": ("Santé et prix des médicaments", R(
        r"\b(medicare|medicaid|drug pric\w+|obesity drug|glp-1|health insur\w+)\b.{0,60}\b(cuts?|rates?|bill|rule|trump|deal|"
        r"cap|negotiat\w*|slash\w*|raise\w*|propos\w*)\b"), None, "secteur de la santé"),
}

VIDES = set("a an the of to in on for and or as at by with from is are was its it after over amid says said "
            "new will be has have that this his her their stock stocks shares".split())


class ErreurSource(Exception):
    pass


def telecharger(url, entetes=None):
    requete = urllib.request.Request(url, headers={"User-Agent": AGENT, **(entetes or {})})
    try:
        with urllib.request.urlopen(requete, timeout=20) as reponse:
            return reponse.read()
    except urllib.error.HTTPError as e:
        raise ErreurSource(f"code {e.code}") from None
    except OSError as e:
        raise ErreurSource(type(e).__name__) from None


def propre(texte):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", texte or ""))).strip()


def lire_flux(nom, url, officiel):
    try:
        racine = ET.fromstring(telecharger(url))
    except ET.ParseError:
        raise ErreurSource("flux illisible") from None
    articles = []
    for item in racine.iter("item"):
        try:
            date = parsedate_to_datetime((item.findtext("pubDate") or "").strip())
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            continue
        articles.append({"titre": propre(item.findtext("title")), "lien": (item.findtext("link") or "").strip(),
                         "date": date.timestamp(), "source": nom, "officiel": officiel})
    return articles


def finnhub(chemin, cle):
    # La cle passe dans un en-tete, elle n'apparait donc jamais dans une adresse.
    try:
        return json.loads(telecharger(FINNHUB + chemin, {"X-Finnhub-Token": cle}))
    except json.JSONDecodeError:
        raise ErreurSource("réponse illisible") from None
    finally:
        time.sleep(PAUSE_API)


def articles_finnhub(donnees, symbole=None):
    return [{"titre": propre(a.get("headline")), "lien": a.get("url") or "", "date": a.get("datetime") or 0,
             "source": a.get("source") or "Finnhub", "officiel": False, "symbole": symbole}
            for a in donnees if isinstance(a, dict)]


def nomme(entreprise, titre):
    return any(re.search(rf"(?<!\w){re.escape(a)}(?!\w)", titre, re.I) for a in entreprise["alias"])


def classer_entreprise(titre):
    for categorie, force, motif in EVENEMENTS:
        if motif.search(titre):
            return categorie, force
    return None


def classer_theme(titre):
    trouves = []
    for cle, (_, fort, moyen, _) in THEMES.items():
        if fort.search(titre):
            trouves.append((3, cle))
        elif moyen and moyen.search(titre):
            trouves.append((2, cle))
    # A importance egale, l'ordre de THEMES l'emporte.
    return max(trouves, key=lambda t: t[0]) if trouves else None


def analyser(article, config):
    """Renvoie la liste des alertes possibles pour un article."""
    titre = article["titre"]
    if not titre or BRUIT.search(titre):
        return []
    alertes = []
    if not article["officiel"]:
        for e in config["entreprises"]:
            if not nomme(e, titre):
                continue
            resultat = classer_entreprise(titre)
            if resultat:
                alertes.append({"cible": e["symbole"], "nom": f"{e['nom']} ({e['symbole']})", "categorie": resultat[0],
                                "force": resultat[1], "concernes": [e["symbole"]], "extra": "", "article": article,
                                "pause": config["pause_entreprise_minutes"]})
    if alertes:
        return alertes
    theme = classer_theme(titre)
    if theme:
        force, cle = theme
        concernes = [e["symbole"] for e in config["entreprises"] if cle in e["themes"]]
        alertes.append({"cible": "theme:" + cle, "nom": THEMES[cle][0], "categorie": "Actualité générale", "force": force,
                        "concernes": concernes, "extra": THEMES[cle][3], "article": article,
                        "pause": config["pause_theme_minutes"]})
    return alertes


def mots(titre):
    return sorted({m for m in re.findall(r"[a-z0-9]+", titre.lower()) if m not in VIDES and len(m) > 1})


def deja_vu(alerte, envoyees, maintenant):
    """Meme article, meme histoire dans un autre media, ou alerte trop recente sur le meme sujet."""
    m = set(mots(alerte["article"]["titre"]))
    for v in envoyees:
        if v["cible"] != alerte["cible"]:
            continue
        if v["id"] == identifiant(alerte):
            return True
        w = set(v["mots"])
        if m and w and len(m & w) / len(m | w) >= 0.5:
            return True
        if (v["categorie"] == alerte["categorie"] and maintenant - v["ts"] < alerte["pause"] * 60
                and alerte["force"] <= v["force"]):
            return True
    return False


def identifiant(alerte):
    a = alerte["article"]
    return hashlib.sha256(f"{alerte['cible']}|{a['lien'] or a['titre']}".encode()).hexdigest()[:16]


def variation(cours, symbole):
    c = cours.get(symbole)
    return f"{symbole} {c['dp']:+.1f} %".replace(".", ",") if c else symbole


def champ_isin(symboles, config):
    """Codes a copier dans la recherche de Trade Republic."""
    trouves = [(e["nom"], e["isin"]) for e in config["entreprises"] if e["symbole"] in symboles and e.get("isin")]
    if not trouves:
        return []
    if len(trouves) == 1:
        texte = f"```\n{trouves[0][1]}\n```"
    else:
        texte = "\n".join(f"`{isin}` {nom}" for nom, isin in trouves)
    return [{"name": "Code ISIN pour Trade Republic", "value": texte[:1024], "inline": False}]


def bloc_actu(alerte, cours, config):
    a = alerte["article"]
    champs = [{"name": "À surveiller (variation du jour)",
               "value": " · ".join(variation(cours, s) for s in alerte["concernes"]) or "-", "inline": False}]
    if alerte["extra"]:
        champs.append({"name": "Aussi", "value": alerte["extra"], "inline": False})
    champs += champ_isin(alerte["concernes"], config)
    bloc = {"title": f"{'🔴' if alerte['force'] == 3 else '🟠'} {alerte['nom']}"[:256],
            "description": f"**{a['titre'][:900]}**\n{alerte['categorie']} · {a['source']} · <t:{int(a['date'])}:R>",
            "color": 0xD93025 if alerte["force"] == 3 else 0xF29900, "fields": champs}
    if a["lien"].startswith(("http://", "https://")):
        bloc["url"] = a["lien"]
    return bloc


def envoyer(webhook, contenu):
    corps = json.dumps({**contenu, "allowed_mentions": {"parse": []}}).encode()
    # wait=true : Discord renvoie le message cree, seule vraie preuve de reception.
    adresse = webhook.split("?")[0] + "?wait=true"
    for _ in range(4):
        requete = urllib.request.Request(adresse, data=corps, method="POST",
                                         headers={"Content-Type": "application/json", "User-Agent": AGENT})
        try:
            with urllib.request.urlopen(requete, timeout=20) as reponse:
                message = json.loads(reponse.read())
            if not (isinstance(message, dict) and message.get("id") and message.get("channel_id")):
                raise ValueError
            print(f"Message reçu par Discord dans le salon numéro {message['channel_id']}.")
            time.sleep(0.5)
            return True
        except ValueError:
            print("L'adresse répond, mais ce n'est pas un webhook Discord.")
            return False
        except urllib.error.HTTPError as e:
            if e.code == 429:
                try:
                    attente = float(json.loads(e.read()).get("retry_after", 2))
                except (ValueError, AttributeError):
                    attente = 2
                time.sleep(min(attente, 30) + 0.2)
                continue
            print(f"Discord a refusé le message (code {e.code}).")
            if e.code < 500:
                return False
        except OSError as e:
            print(f"Discord injoignable ({type(e).__name__}).")
        time.sleep(2)
    return False


def main():
    webhook = os.environ.get("DISCORD_WEBHOOK", "").strip()
    cle = os.environ.get("FINNHUB_KEY", "").strip()
    manuel = os.environ.get("MANUEL") == "true"
    if webhook and not webhook.startswith(("https://", "http://127.0.0.1")):
        sys.exit("DISCORD_WEBHOOK n'est pas une adresse web : elle doit commencer par https://discord.com/api/webhooks/")
    if not webhook:
        sys.exit("Il manque le secret DISCORD_WEBHOOK dans les réglages du dépôt GitHub.")
    try:
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        sys.exit(f"config.json contient une erreur à la ligne {e.lineno} (souvent une virgule en trop ou manquante).")

    premiere_fois = not ETAT.exists()
    etat = {"envoyees": [], "cours": {}} if premiere_fois else json.loads(ETAT.read_text(encoding="utf-8"))
    maintenant = time.time()
    etat["envoyees"] = [v for v in etat["envoyees"] if maintenant - v["ts"] < 2 * 86400]

    articles, cours, ok, pannes = [], {}, 0, []

    def essayer(nom, action):
        nonlocal ok
        try:
            resultat = action()
            ok += 1
            return resultat
        except ErreurSource as e:
            pannes.append(f"{nom} ({e})")
            return None

    for nom, url, officiel in FLUX:
        articles += essayer(nom, lambda: lire_flux(nom, url, officiel)) or []
    if cle:
        jour = datetime.now(timezone.utc)
        periode = f"&from={(jour - timedelta(days=1)):%Y-%m-%d}&to={jour:%Y-%m-%d}"
        articles += articles_finnhub(essayer("Finnhub général", lambda: finnhub("/news?category=general", cle)) or [])
        for e in config["entreprises"]:
            s = e["symbole"]
            q = essayer(f"Cours {s}", lambda: finnhub(f"/quote?symbol={s}", cle))
            if isinstance(q, dict) and isinstance(q.get("dp"), (int, float)) and q.get("t"):
                cours[s] = q
            articles += articles_finnhub(
                essayer(f"Actu {s}", lambda: finnhub(f"/company-news?symbol={s}{periode}", cle)) or [], s)
    else:
        pannes.append("Finnhub (secret FINNHUB_KEY absent)")

    print(f"{len(articles)} articles lus, {ok} sources OK, {len(pannes)} en panne.")
    for p in pannes:
        print(" -", p)

    # Actualites recentes, les plus importantes d'abord
    age_max = config["age_max_minutes"] * 60
    candidates = [al for a in articles if -600 < maintenant - a["date"] < age_max for al in analyser(a, config)]
    candidates.sort(key=lambda al: (-al["force"], al["article"]["date"]))
    a_envoyer, provisoires = [], list(etat["envoyees"])
    for al in candidates:
        if deja_vu(al, provisoires, maintenant):
            continue
        trace = {"id": identifiant(al), "cible": al["cible"], "categorie": al["categorie"], "force": al["force"],
                 "ts": int(maintenant), "mots": mots(al["article"]["titre"])}
        provisoires.append(trace)
        a_envoyer.append((bloc_actu(al, cours, config), lambda t=trace: etat["envoyees"].append(t)))

    # Fortes variations de cours, meme sans actualite reperee
    noms = {e["symbole"]: e["nom"] for e in config["entreprises"]}
    seuil = config["seuil_variation_pct"]
    for s, q in cours.items():
        niveau = int(abs(q["dp"]) // seuil)
        if niveau < 1 or maintenant - q["t"] > 3600:
            continue
        sens = "hausse" if q["dp"] > 0 else "baisse"
        repere = f"{datetime.fromtimestamp(q['t'], timezone.utc):%Y-%m-%d}|{sens}"
        ancien = etat["cours"].get(s, {})
        if ancien.get("repere") == repere and ancien.get("niveau", 0) >= niveau:
            continue
        recents = sorted((a for a in articles if a.get("symbole") == s and maintenant - a["date"] < 86400
                          and a["titre"] and not BRUIT.search(a["titre"])
                          and nomme(next(e for e in config["entreprises"] if e["symbole"] == s), a["titre"])),
                         key=lambda a: -a["date"])[:3]
        texte = f"**{q['dp']:+.1f} % aujourd'hui**, cours {q['c']:.2f} $".replace(".", ",")
        if recents:
            texte += "\n\nDernières actualités, cause non confirmée :\n" + "\n".join(f"• {a['titre'][:200]}" for a in recents)
        a_envoyer.append(({"title": f"{'📈' if sens == 'hausse' else '📉'} {noms[s]} ({s}) : forte {sens}",
                           "description": texte, "color": 0x1A73E8, "fields": champ_isin([s], config)},
                          lambda s=s, r=repere, n=niveau: etat["cours"].update({s: {"repere": r, "niveau": n}})))

    echec = False
    if premiere_fois or manuel:
        bilan = (f"✅ Les alertes fonctionnent. {len(articles)} articles lus, {len(cours)} cours reçus, "
                 f"{len(a_envoyer)} alerte(s) à envoyer.")
        if pannes:
            bilan += "\n⚠️ Sources sans réponse : " + ", ".join(pannes)
        echec = not envoyer(webhook, {"content": bilan[:1900]})

    # Lots de 5 blocs ; une alerte n'est memorisee que si Discord l'a acceptee.
    for i in range(0, len(a_envoyer), 5):
        if echec:
            break
        lot = a_envoyer[i:i + 5]
        if envoyer(webhook, {"embeds": [bloc for bloc, _ in lot]}):
            for _, memoriser in lot:
                memoriser()
        else:
            echec = True

    if not (premiere_fois and echec):
        ETAT.write_text(json.dumps(etat, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    print(f"{len(a_envoyer)} alerte(s) préparée(s).")
    if echec:
        sys.exit("Envoi Discord impossible : vérifie le secret DISCORD_WEBHOOK.")
    if ok == 0:
        sys.exit("Aucune source n'a répondu.")


if __name__ == "__main__":
    main()
