"""
Simulation de financement automobile.

Lit `backend/documents/vehicules.xlsx`, selectionne les trois vehicules les
plus compatibles avec le budget et le salaire de l'utilisateur, calcule pour
chacun un plan de paiement complet, et demande au LLM une analyse
comparative entre ces trois options.
"""

import json
import math
import re
import zipfile
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path
from typing import Any

from llama_index.core import Settings

from backend.config import RAGConfig

VEHICLES_FILE = Path(RAGConfig.DOCUMENTS_DIR) / "vehicules.xlsx"
ANNUAL_RATE = 0.105
MAX_SALARY_RATIO = 0.35
MIN_DOWN_PAYMENT_RATIO = 0.10

NS = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _normalize_key(value: str) -> str:
    """
    Transforme un en-tête de colonne Excel (ex : "Prix DT") en clé de
    dictionnaire normalisée (ex : "prix_dt") : minuscules, espaces/symboles
    remplacés par des underscores, underscores de bord supprimés.
    """
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


def _column_index(cell_ref: str) -> int:
    """
    Convertit une référence de cellule Excel (ex : "C12") en index de
    colonne base 0 (ex : "C" -> 2), en décodant les lettres de la colonne
    selon la numérotation alphabétique du format XLSX (A=1, B=2, ..., Z=26,
    AA=27, ...).
    """
    letters = re.sub(r"\d", "", cell_ref)
    value = 0
    for char in letters:
        value = value * 26 + ord(char.upper()) - 64
    return value - 1


def _cell_value(cell: ET.Element, shared_strings: list[str]) -> str:
    """
    Extrait la valeur textuelle d'une cellule XLSX brute (élément XML
    <c>), en tenant compte du type de cellule indiqué par l'attribut "t" :
    - "inlineStr" : texte inline, concatène tous les nœuds <a:t>.
    - "s" : référence vers la table de chaînes partagées (shared_strings),
      résolue par son index.
    - autre/absent : valeur numérique ou brute, lue directement dans <a:v>.

    Retourne une chaîne vide si la cellule n'a pas de valeur (<a:v> absent).
    """
    cell_type = cell.attrib.get("t")

    if cell_type == "inlineStr":
        return "".join(text.text or "" for text in cell.findall(".//a:t", NS))

    value = cell.find("a:v", NS)
    if value is None:
        return ""

    raw = value.text or ""
    if cell_type == "s":
        return shared_strings[int(raw)]
    return raw


@lru_cache(maxsize=1)
def load_vehicles() -> list[dict[str, Any]]:
    """
    Lit le catalogue de véhicules depuis le fichier `vehicules.xlsx` et le
    transforme en liste de dictionnaires {marque, modele, sous_modele,
    gamme, prix_dt}.

    Le fichier XLSX est lu manuellement (zipfile + ElementTree) plutôt
    qu'avec une bibliothèque externe (ex : openpyxl) pour éviter une
    dépendance supplémentaire :
    1. Ouvre l'archive ZIP XLSX et résout, via les relations du classeur
       (workbook.xml.rels), le chemin de la première feuille.
    2. Charge la table de chaînes partagées (sharedStrings.xml) si elle
       existe.
    3. Parcourt chaque ligne de la feuille, reconstruit les valeurs de
       cellules dans l'ordre des colonnes (en comblant les colonnes vides).
    4. Utilise la première ligne comme en-têtes (normalisés via
       _normalize_key), puis construit un dictionnaire par ligne suivante.
       Les lignes dont le prix ("prix_dt") n'est pas un nombre valide sont
       ignorées.

    Le résultat est mis en cache (lru_cache) car le fichier ne change pas
    pendant l'exécution du serveur ; toute modification du fichier exige un
    redémarrage du processus pour être prise en compte.

    Lève FileNotFoundError si le fichier n'existe pas à l'emplacement
    attendu (RAGConfig.DOCUMENTS_DIR / "vehicules.xlsx").
    """
    if not VEHICLES_FILE.exists():
        raise FileNotFoundError(f"Fichier introuvable : {VEHICLES_FILE}")

    with zipfile.ZipFile(VEHICLES_FILE) as archive:
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        relmap = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels}

        shared_strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared_root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in shared_root.findall("a:si", NS):
                shared_strings.append("".join(text.text or "" for text in item.findall(".//a:t", NS)))

        first_sheet = workbook.find("a:sheets", NS)[0]
        rel_id = first_sheet.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]
        target = relmap[rel_id].lstrip("/")
        sheet_path = target if target.startswith("xl/") else f"xl/{target}"
        sheet = ET.fromstring(archive.read(sheet_path))

        rows = []
        for row in sheet.findall(".//a:sheetData/a:row", NS):
            values = []
            for cell in row.findall("a:c", NS):
                index = _column_index(cell.attrib["r"])
                while len(values) <= index:
                    values.append("")
                values[index] = _cell_value(cell, shared_strings)
            rows.append(values)

    if not rows:
        return []

    headers = [_normalize_key(header) for header in rows[0]]
    vehicles = []
    for row in rows[1:]:
        item = {headers[index]: row[index] if index < len(row) else "" for index in range(len(headers))}
        try:
            price = float(str(item.get("prix_dt", "")).replace(",", "."))
        except ValueError:
            continue

        vehicles.append(
            {
                "marque": item.get("marque", "").strip(),
                "modele": item.get("modele", "").strip(),
                "sous_modele": item.get("sous_modele", "").strip(),
                "gamme": item.get("gamme", "").strip(),
                "prix_dt": round(price, 2),
            }
        )

    return vehicles


def monthly_payment(principal: float, months: int, annual_rate: float = ANNUAL_RATE) -> float:
    """
    Calcule la mensualité d'un prêt amortissable à taux fixe, selon la
    formule standard des annuités constantes :

        M = P * r / (1 - (1 + r)^-n)

    où P est le montant financé (principal), r le taux d'intérêt mensuel
    (annual_rate / 12) et n le nombre de mensualités (months).

    Retourne 0 si le montant à financer est nul ou négatif (rien à
    financer). Si le taux mensuel est nul (taux annuel = 0), la mensualité
    se réduit à un simple remboursement linéaire (principal / months).
    """
    if principal <= 0:
        return 0

    monthly_rate = annual_rate / 12
    if monthly_rate == 0:
        return principal / months

    return principal * monthly_rate / (1 - math.pow(1 + monthly_rate, -months))


def build_payment_schedule(principal: float, months: int, monthly: float) -> list[dict[str, float]]:
    """
    Construit l'échéancier mois par mois d'un prêt amortissable, à partir
    du montant financé (principal), de la durée (months) et de la
    mensualité fixe déjà calculée (monthly, via monthly_payment).

    Pour chaque mois, calcule :
    - "interest" : intérêts du mois = solde restant * taux mensuel.
    - "principal" : part de capital remboursée = mensualité - intérêts
      (jamais négative, plafonnée à 0 si la mensualité ne couvre pas les
      intérêts).
    - "balance" : nouveau solde restant après remboursement (jamais
      négatif).

    Retourne la liste complète des lignes d'échéancier (une par mois), dans
    l'ordre chronologique, chaque valeur étant arrondie à 2 décimales.
    """
    balance = principal
    monthly_rate = ANNUAL_RATE / 12
    schedule = []

    for month in range(1, months + 1):
        interest = balance * monthly_rate
        principal_paid = max(0, monthly - interest)
        balance = max(0, balance - principal_paid)
        schedule.append(
            {
                "month": month,
                "payment": round(monthly, 2),
                "principal": round(principal_paid, 2),
                "interest": round(interest, 2),
                "balance": round(balance, 2),
            }
        )

    return schedule


def score_vehicle(vehicle: dict[str, Any], budget_initial: float, salary: float, months: int) -> dict[str, Any]:
    """
    Évalue l'adéquation d'un véhicule donné au budget et au salaire de
    l'utilisateur, et calcule un score permettant de classer les véhicules
    entre eux.

    Calculs effectués :
    - apport (down_payment) : le budget initial de l'utilisateur, plafonné
      au prix du véhicule (on ne finance jamais plus que le prix).
    - montant_finance : le reste à financer (prix - apport).
    - mensualite : calculée via monthly_payment() sur le montant financé.
    - mensualite_max : plafond de mensualité acceptable, fixé à
      MAX_SALARY_RATIO (35%) du salaire, règle d'usage du secteur du
      financement automobile pour limiter le taux d'endettement.
    - abordable : True si l'apport couvre au moins l'apport minimum exigé
      (MIN_DOWN_PAYMENT_RATIO, 10% du prix) ET si la mensualité ne dépasse
      pas le plafond mensualite_max.

    Système de score (utilisé ensuite pour classer les véhicules
    abordables entre eux et choisir la meilleure recommandation) :
    - Si abordable : score de base de 100, bonus proportionnel au prix
      (favorise les véhicules de gamme plus élevée parmi les abordables,
      plafonné à 120), pénalité si le taux d'endettement (utilization)
      s'écarte d'une cible de 78% jugée optimale (ni trop bas, ce qui
      gâcherait de la capacité d'emprunt, ni trop proche de 100%, ce qui
      laisserait peu de marge).
    - Si non abordable : score négatif, pénalisé par le dépassement de
      mensualité et/ou le manque d'apport, pour classer les véhicules
      inabordables du moins mauvais au plus mauvais (utilisé en dernier
      recours si aucun véhicule n'est abordable).

    Retourne le dictionnaire du véhicule enrichi de tous ces champs
    calculés.
    """
    price = vehicle["prix_dt"]
    min_down_payment = price * MIN_DOWN_PAYMENT_RATIO
    down_payment = min(budget_initial, price)
    financed_amount = max(0, price - down_payment)
    monthly = monthly_payment(financed_amount, months)
    max_monthly = salary * MAX_SALARY_RATIO
    affordable = budget_initial >= min_down_payment and monthly <= max_monthly

    utilization = monthly / max_monthly if max_monthly else 999
    score = 0
    if affordable:
        score += 100
        score += min(price / 1000, 120)
        score -= abs(0.78 - utilization) * 30
    else:
        score -= max(0, monthly - max_monthly) / 100
        score -= max(0, min_down_payment - budget_initial) / 100

    return {
        **vehicle,
        "apport": round(down_payment, 2),
        "montant_finance": round(financed_amount, 2),
        "mensualite": round(monthly, 2),
        "mensualite_max": round(max_monthly, 2),
        "apport_minimum": round(min_down_payment, 2),
        "abordable": affordable,
        "score": score,
    }


PROFILES = {
    "conservative": {"label": "Conservateur", "duration_delta": 12, "monthly_limit_ratio": 0.28},
    "balanced": {"label": "Équilibré", "duration_delta": 0, "monthly_limit_ratio": 0.35},
    "accelerated": {"label": "Accéléré", "duration_delta": -12, "monthly_limit_ratio": 0.42},
}


def build_llm_explanation(options: list[dict[str, Any]], user_input: dict[str, Any]) -> str:
    """
    Génère le texte explicatif accompagnant la simulation : une analyse
    comparative en langage naturel entre les (jusqu'à) trois véhicules
    proposés (options), sans verser dans une justification de type
    "explainable AI" du score interne de l'algorithme.

    Si un LLM est configuré (Settings.llm), construit un prompt en
    français demandant explicitement ce format de réponse et lui transmet
    les options et les paramètres saisis par le client (JSON). En cas
    d'absence de LLM ou d'erreur d'appel, retourne un texte de repli
    (fallback) généré localement avec les mêmes informations essentielles.
    """
    best = options[0]
    others = ", ".join(f"{o['marque']} {o['modele']}" for o in options[1:])
    fallback = (
        f"Sur la base de votre apport de {best['apport']} DT, de votre salaire et de la duree de "
        f"{best['duree_mois']} mois, le {best['marque']} {best['modele']} ({best['sous_modele']}) offre le "
        f"meilleur compromis avec une mensualite de {best['mensualite']} DT et un cout total de "
        f"{best['cout_total']} DT. "
        + (f"Les options {others} restent comparables mais presentent une mensualite ou un cout total moins "
           "favorable au regard de votre budget. " if others else "")
        + "Comparez les mensualites et le cout total de chaque option avant de faire votre choix final."
    )

    try:
        llm = Settings.llm
    except Exception:
        llm = None

    if llm is None:
        return fallback

    prompt = (
        "Tu es un assistant de financement automobile en Tunisie. Redige une reponse courte et claire en "
        "francais qui COMPARE les vehicules proposes entre eux (mensualite, cout total, interets, "
        "abordabilite). Ne promets pas l'acceptation du dossier. Ta reponse ne doit PAS etre une "
        "justification de type explainable AI sur la maniere dont l'algorithme a score les vehicules. "
        "Termine par une recommandation breve sur l'option la plus adaptee au budget et au salaire du "
        "client. Reste concis (4 a 6 phrases).\n"
        "Donnees JSON :\n"
        f"{json.dumps({'options': options, 'client': user_input}, ensure_ascii=False)}"
    )

    try:
        response = llm.complete(prompt)
        return str(response).strip() or fallback
    except Exception:
        return fallback


def _build_vehicle_option(vehicle: dict[str, Any], budget_initial: float, salaire: float, duree_mois: int, profile_key: str) -> dict[str, Any]:
    """Calcule le plan de financement complet d'un véhicule donné pour le profil de paiement choisi."""
    profile = PROFILES.get(profile_key, PROFILES["balanced"])
    duration = max(6, min(84, duree_mois + profile["duration_delta"]))
    down_payment = min(budget_initial, vehicle["prix_dt"])
    financed_amount = max(0, vehicle["prix_dt"] - down_payment)
    monthly = monthly_payment(financed_amount, duration)
    max_monthly = salaire * profile["monthly_limit_ratio"]
    affordable = down_payment >= vehicle["prix_dt"] * MIN_DOWN_PAYMENT_RATIO and monthly <= max_monthly
    schedule = build_payment_schedule(financed_amount, duration, monthly)
    total_paid = down_payment + sum(row["payment"] for row in schedule)
    interest_total = sum(row["interest"] for row in schedule)

    return {
        **vehicle,
        "apport": round(down_payment, 2),
        "montant_finance": round(financed_amount, 2),
        "mensualite": round(monthly, 2),
        "mensualite_max": round(max_monthly, 2),
        "duree_mois": duration,
        "cout_total": round(total_paid, 2),
        "interets_total": round(interest_total, 2),
        "abordable": affordable,
        "schedule": schedule,
    }


def simulate_vehicle_plan(budget_initial: float, salaire: float, duree_mois: int, option_profile: str | None = None) -> dict[str, Any]:
    """
    Point d'entrée principal du simulateur : à partir du budget initial,
    du salaire mensuel et de la durée souhaitée, sélectionne les trois
    véhicules les plus adaptés du catalogue et fournit une analyse
    comparative entre ces options (ex : i20 vs Rio vs Clio 5).

    Déroulement :
    1. Valide les entrées (budget >= 0, salaire > 0, durée entre 6 et 84
       mois) ; lève une ValueError sinon.
    2. Charge le catalogue de véhicules (load_vehicles) et lève une
       ValueError s'il est vide.
    3. Calcule, pour chaque véhicule, son score d'adéquation (score_vehicle)
       sur la durée demandée, afin de classer les véhicules entre eux.
    4. Classe en priorité les véhicules abordables par score décroissant ;
       si aucun véhicule n'est abordable avec ce budget/salaire, classe
       l'ensemble des véhicules pour proposer la meilleure approximation
       possible (transparence : le champ "abordable" indiquera alors False).
    5. Retient les trois premiers véhicules du classement comme options à
       comparer (le premier étant la recommandation).
    6. Calcule pour chacune de ces trois options son plan de financement
       complet (apport, montant finance, mensualite, duree ajustee selon
       le profil de paiement choisi, cout total, interets totaux) via
       _build_vehicle_option.
    7. Génère une explication textuelle comparative (build_llm_explanation)
       entre les trois options.

    Retourne un dictionnaire structuré {options, summary, schedule,
    explanation} consommé directement par le frontend
    (frontend/script.js) pour afficher la comparaison des trois options.
    """
    if budget_initial < 0:
        raise ValueError("Le budget initial doit etre positif.")
    if salaire <= 0:
        raise ValueError("Le salaire doit etre superieur a 0.")
    if duree_mois < 6 or duree_mois > 84:
        raise ValueError("La duree doit etre comprise entre 6 et 84 mois.")

    vehicles = load_vehicles()
    if not vehicles:
        raise ValueError("Aucun vehicule disponible dans le fichier Excel.")

    profile_key = (option_profile or "balanced").strip().lower()
    if profile_key not in PROFILES:
        profile_key = "balanced"

    scored = [score_vehicle(vehicle, budget_initial, salaire, duree_mois) for vehicle in vehicles]
    affordable = [vehicle for vehicle in scored if vehicle["abordable"]]
    ranked = sorted(affordable or scored, key=lambda item: item["score"], reverse=True)
    top_vehicles = ranked[:3]

    options = [
        _build_vehicle_option(vehicle, budget_initial, salaire, duree_mois, profile_key)
        for vehicle in top_vehicles
    ]
    for index, option in enumerate(options):
        option["recommended"] = index == 0

    best = options[0]
    user_input = {
        "budget_initial": budget_initial,
        "salaire": salaire,
        "duree_mois": duree_mois,
        "taux_annuel": ANNUAL_RATE,
        "ratio_endettement_max": MAX_SALARY_RATIO,
        "option_profile": profile_key,
        "option_profile_label": PROFILES[profile_key]["label"],
    }

    return {
        "options": options,
        "summary": {
            "prix": best["prix_dt"],
            "apport": best["apport"],
            "montant_finance": best["montant_finance"],
            "mensualite": best["mensualite"],
            "mensualite_max": best["mensualite_max"],
            "duree_mois": best["duree_mois"],
            "taux_annuel": ANNUAL_RATE,
            "cout_total": best["cout_total"],
            "interets_total": best["interets_total"],
            "abordable": best["abordable"],
        },
        "schedule": best["schedule"],
        "explanation": build_llm_explanation(options, user_input),
    }
