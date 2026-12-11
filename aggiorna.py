"""Film gratis di oggi: TV in chiaro + streaming gratuito, con locandina e voto IMDb.

Uso:  python aggiorna.py          -> rigenera index.html
Fonti (tutte gratuite, senza chiave):
  - guida TV XMLTV: iptv-epg.org (principale) + epgshare01 (integrazione)
  - JustWatch (API pubblica del sito): piattaforme gratuite, locandine, id IMDb
  - IMDb datasets ufficiali (title.ratings.tsv.gz, aggiornato ogni giorno): voti
"""
from __future__ import annotations

import concurrent.futures as cf
import datetime as dt
import gzip
import html
import json
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

QUI = Path(__file__).resolve().parent
CACHE = QUI / "cache"
UA = {"User-Agent": "Mozilla/5.0 (film-gratis personale)"}

EPG_FONTI = [
    "https://iptv-epg.org/files/epg-it.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_IT1.xml.gz",
]
IMDB_RATINGS = "https://datasets.imdbws.com/title.ratings.tsv.gz"
JW = "https://apis.justwatch.com/graphql"
JW_IMG = "https://images.justwatch.com"

# Canali gratuiti del digitale terrestre: chiave normalizzata -> nome mostrato, numero LCN
CANALI = {
    "rai1": ("Rai 1", 1), "rai2": ("Rai 2", 2), "rai3": ("Rai 3", 3),
    "rete4": ("Rete 4", 4), "canale5": ("Canale 5", 5), "italia1": ("Italia 1", 6),
    "la7": ("La7", 7), "tv8": ("TV8", 8), "nove": ("Nove", 9),
    "20": ("20 Mediaset", 20), "mediaset20": ("20 Mediaset", 20), "rai4": ("Rai 4", 21),
    "iris": ("Iris", 22), "rai5": ("Rai 5", 23), "raimovie": ("Rai Movie", 24),
    "raipremium": ("Rai Premium", 25), "cielo": ("Cielo", 26),
    "27twentyseven": ("27 Twentyseven", 27), "mediaset27twentyseven": ("27 Twentyseven", 27),
    "tv2000": ("TV2000", 28), "la7d": ("La7d", 29), "la5": ("La5", 30),
    "realtime": ("Real Time", 31), "warnertv": ("Warner TV", 37),
    "topcrime": ("Top Crime", 39), "italia2": ("Italia 2", 49),
    "raistoria": ("Rai Storia", 54), "cine34": ("Cine34", 55),
    "raigulp": ("Rai Gulp", 42), "super": ("Super!", 47), "cartoonito": ("Cartoonito", 46),
}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", s)


def canale_da_id(cid: str) -> str | None:
    base = re.sub(r"\.it$", "", cid, flags=re.I)
    base = re.sub(r"\.?(hd|\d{3,4})\.*$", "", base, flags=re.I)  # Rai.1.HD..101 -> Rai.1
    base = re.sub(r"(hd)?\.*\d{3,4}$", "", base, flags=re.I)
    k = norm(base)
    k = re.sub(r"hd$", "", k)
    if k in CANALI:
        return k
    return None


# ---------- ora italiana senza tzdata ----------
def _ultima_domenica(anno: int, mese: int) -> dt.date:
    d = dt.date(anno, mese + 1, 1) - dt.timedelta(days=1) if mese < 12 else dt.date(anno, 12, 31)
    return d - dt.timedelta(days=(d.weekday() + 1) % 7)


def a_ora_italiana(utc: dt.datetime) -> dt.datetime:
    a = utc.year
    inizio = dt.datetime.combine(_ultima_domenica(a, 3), dt.time(1))
    fine = dt.datetime.combine(_ultima_domenica(a, 10), dt.time(1))
    off = 2 if inizio <= utc.replace(tzinfo=None) < fine else 1
    return utc.replace(tzinfo=None) + dt.timedelta(hours=off)


def parse_xmltv_time(s: str) -> dt.datetime:
    m = re.match(r"(\d{14})\s*([+-]\d{4})?", s)
    t = dt.datetime.strptime(m.group(1), "%Y%m%d%H%M%S")
    if m.group(2):
        sign = 1 if m.group(2)[0] == "+" else -1
        t -= sign * dt.timedelta(hours=int(m.group(2)[1:3]), minutes=int(m.group(2)[3:]))
    return a_ora_italiana(t)  # da UTC a ora italiana (naive)


# ---------- rete ----------
def scarica(url: str, dest: Path, max_ore: float) -> Path | None:
    if dest.exists() and time.time() - dest.stat().st_mtime < max_ore * 3600:
        return dest
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=120) as r:
            dati = r.read()
        dest.write_bytes(dati)
        return dest
    except Exception as e:  # una fonte giù non deve fermare tutto
        print(f"  ! non scaricato {url}: {e}", file=sys.stderr)
        return dest if dest.exists() else None


_jw_lock = threading.Lock()
_jw_ultimo = [0.0]
JW_PAUSA = 0.6  # secondi minimi tra due richieste: JustWatch blocca chi corre troppo (errore 429)


def jw(query: str, variabili: dict) -> dict:
    corpo = json.dumps({"query": query, "variables": variabili}).encode()
    for tentativo in range(7):
        with _jw_lock:  # una richiesta alla volta, ben distanziate
            attesa = _jw_ultimo[0] + JW_PAUSA - time.time()
            if attesa > 0:
                time.sleep(attesa)
            try:
                req = urllib.request.Request(JW, data=corpo, headers={**UA, "Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=40) as r:
                    return json.load(r)["data"]
            except urllib.error.HTTPError as e:
                errore = e
                pausa = int(e.headers.get("Retry-After") or 0) or 15 * (tentativo + 1) if e.code == 429 else 3 * (tentativo + 1)
            except Exception as e:
                errore, pausa = e, 3 * (tentativo + 1)
            finally:
                _jw_ultimo[0] = time.time()
            if tentativo == 6:
                raise errore
            print(f"  ... JustWatch: {errore}, riprovo tra {pausa}s", file=sys.stderr)
            time.sleep(min(pausa, 90))
    return {}


def poster(url: str | None) -> str | None:
    if not url:
        return None
    return JW_IMG + url.replace("{profile}", "s332").replace("{format}", "webp")


# ---------- TV ----------
NON_FILM = ("tg", "telegiornale", "notiziario", "informazione", "news", "talk", "soap", "serie", "fiction",
            "telefilm", "reality", "variet", "quiz", "game", "sport", "calcio", "cartoni", "ragazzi", "bambini",
            "kids", "intrattenimento", "magazine", "rubrica", "documentar", "musica", "show", "meteo", "religion",
            "televendita", "attualit", "cucina", "lifestyle", "mondo e tendenze", "talent", "miniserie")


def film_in_tv(giorni: list[dt.date]) -> list[dict]:
    """Film dichiarati (categoria «Film») e candidati (programmi lunghi senza categoria da non-film)."""
    tutti: list[dict] = []
    veti: list[tuple] = []  # programmi che almeno una guida classifica come non-film
    for i, url in enumerate(EPG_FONTI):
        f = scarica(url, CACHE / f"epg{i}.xml.gz", max_ore=10)
        if not f:
            continue
        try:
            radice = ET.parse(gzip.open(f)).getroot()
        except Exception as e:
            print(f"  ! guida TV illeggibile {url}: {e}", file=sys.stderr)
            continue
        for p in radice.iter("programme"):
            k = canale_da_id(p.get("channel", ""))
            if not k or not p.get("stop"):
                continue
            inizio = parse_xmltv_time(p.get("start"))
            fine = parse_xmltv_time(p.get("stop"))
            durata = int((fine - inizio).total_seconds() // 60)
            giorno_tv = (inizio - dt.timedelta(hours=5)).date()  # la notte fino alle 5 conta col giorno prima
            if giorno_tv not in giorni:
                continue
            cats = [(c.text or "").strip() for c in p.findall("category") if (c.text or "").strip()]
            basse = [c.lower() for c in cats]
            sicuro = "film" in basse
            if not sicuro:
                if any(n in c for c in basse for n in NON_FILM):
                    veti.append((CANALI[k][0], norm(p.findtext("title") or "")[:10], inizio))
                    continue
                if not 70 <= durata <= 240:
                    continue
            titolo = re.sub(r"\s*-\s*(PrimaTv|Prima Tv|1a ?Tv)$", "", (p.findtext("title") or "").strip(), flags=re.I)
            anno = (p.findtext("date") or "")[:4]
            generi = [c for c in cats if c.lower() not in ("film", "cinema")]
            nome, lcn = CANALI[k]
            tutti.append({
                "titolo": titolo, "anno": int(anno) if anno.isdigit() else None,
                "canale": nome, "lcn": lcn, "giorno": giorno_tv.isoformat(),
                "inizio": inizio.strftime("%H:%M"), "inizio_ts": inizio.isoformat(timespec="minutes"),
                "_t": inizio, "durata": durata, "genere": generi[0] if generi else "",
                "regia": ", ".join(d.text for d in p.iter("director") if d.text),
                "trama": (p.findtext("desc") or "").strip(), "sicuro": sicuro, "_fonte": i,
            })
    # doppioni tra le due guide: stesso canale, titolo simile, inizio entro 90 minuti (le guide a volte sfasano) -> tengo il più ricco
    tutti = [f for f in tutti if f["sicuro"] or not any(
        c == f["canale"] and t == norm(f["titolo"])[:10] and abs((i - f["_t"]).total_seconds()) <= 90 * 60
        for c, t, i in veti)]
    tutti.sort(key=lambda x: (not x["sicuro"], x["_fonte"]))
    tenuti: list[dict] = []
    for f in tutti:
        doppio = next((g for g in tenuti if g["canale"] == f["canale"] and norm(g["titolo"])[:10] == norm(f["titolo"])[:10]
                       and abs((g["_t"] - f["_t"]).total_seconds()) <= 90 * 60), None)
        if doppio:
            for campo in ("anno", "regia", "trama", "genere"):
                if not doppio[campo] and f[campo]:
                    doppio[campo] = f[campo]
            continue
        tenuti.append(f)
    for f in tenuti:
        f.pop("_t"); f.pop("_fonte")
    return sorted(tenuti, key=lambda x: (x["inizio_ts"], x["lcn"]))


CERCA = """query($country: Country!, $language: Language!, $s: String!) {
  popularTitles(country: $country, first: 6, filter: {searchQuery: $s, objectTypes: [MOVIE]}) {
    edges { node { ... on Movie { content(country: $country, language: $language) {
      title originalTitle originalReleaseYear posterUrl externalIds { imdbId } } } } } } }"""


def cerca_jw(titolo: str, anno: int | None, cache: dict) -> dict | None:
    """Cerca il film su JustWatch. «titolo_uguale» = il titolo coincide (serve per i candidati non dichiarati)."""
    chiave = f"v2|{norm(titolo)}|{anno or ''}"
    if chiave in cache:
        return cache[chiave]
    candidati = [titolo]
    for sep in (" - ", "/", ": "):
        if sep in titolo:
            candidati.append(titolo.split(sep)[0].strip())
    trovato = None
    for q in dict.fromkeys(candidati):
        try:
            dati = jw(CERCA, {"country": "IT", "language": "it", "s": q})
        except Exception:
            return None  # non mettere in cache un errore di rete
        nodi = [e["node"].get("content") for e in dati["popularTitles"]["edges"] if e["node"].get("content")]

        def p_titolo(c):
            nomi = {norm(c["title"]), norm(c.get("originalTitle") or "")}
            return 3 if norm(titolo) in nomi else 2 if norm(q) in nomi else 0

        def p_anno(c):
            if not anno or not c.get("originalReleaseYear"):
                return 0
            diff = abs(c["originalReleaseYear"] - anno)
            return 3 if diff == 0 else 2 if diff == 1 else -9

        for pos, c in enumerate(nodi):
            c["_p"] = p_titolo(c) + p_anno(c) + (1 if pos == 0 else 0)
        if not nodi:
            continue
        m = max(nodi, key=lambda c: c["_p"])
        if (p_titolo(m) >= 2 and p_anno(m) >= 0) or (p_anno(m) == 3 and m is nodi[0]):
            trovato = {
                "imdb": (m.get("externalIds") or {}).get("imdbId"),
                "poster": poster(m.get("posterUrl")),
                "titolo_originale": m.get("originalTitle"),
                "anno_jw": m.get("originalReleaseYear"),
                "titolo_uguale": p_titolo(m) >= 2,
            }
            break
    cache[chiave] = trovato
    return trovato


# ---------- streaming ----------
STREAM = """query($country: Country!, $language: Language!, $first: Int!, $after: String, $f: TitleFilter) {
  popularTitles(country: $country, first: $first, after: $after, filter: $f) {
    pageInfo { endCursor hasNextPage }
    edges { node { id ... on Movie {
      content(country: $country, language: $language) {
        title originalTitle originalReleaseYear runtime shortDescription posterUrl
        genres { shortName } credits(role: DIRECTOR) { name } externalIds { imdbId } }
      offers(country: $country, platform: WEB) { monetizationType standardWebURL package { clearName } } } } } } }"""

GENERI = {"act": "Azione", "ani": "Animazione", "cmy": "Commedia", "crm": "Crime", "doc": "Documentario",
          "drm": "Dramma", "eur": "Europeo", "fml": "Famiglia", "fnt": "Fantasy", "hst": "Storico",
          "hrr": "Horror", "msc": "Musicale", "rma": "Romantico", "scf": "Fantascienza", "spt": "Sport",
          "trl": "Thriller", "war": "Guerra", "wsn": "Western", "rly": "Reality"}


# offerte «gratis» che in realtà richiedono un abbonamento o un account a pagamento
SOLO_ABBONATI = {"Now TV", "Amazon Prime Video", "Netflix", "Disney Plus", "Sky Go", "Paramount Plus", "Apple TV Plus"}


PRIME = {"Amazon Prime Video", "Amazon Prime Video with Ads"}


def offerte_gratis(n: dict) -> dict:
    """Piattaforme gratuite (anche con pubblicità), escluse quelle che chiedono un abbonamento."""
    out = {}
    for o in n.get("offers") or []:
        if o["monetizationType"] in ("FREE", "ADS") and o["package"]["clearName"] not in SOLO_ABBONATI:
            out.setdefault(o["package"]["clearName"], o["standardWebURL"])
    return out


def offerte_prime(n: dict) -> dict:
    """Solo film compresi nell'abbonamento Prime (niente noleggio, acquisto o canali extra)."""
    for o in n.get("offers") or []:
        if o["monetizationType"] == "FLATRATE" and o["package"]["clearName"] in PRIME:
            return {"Prime Video": o["standardWebURL"]}
    return {}


def film_in_streaming(quanti: int = 500, filtro: dict | None = None, scegli=offerte_gratis) -> list[dict]:
    filtro = filtro or {"objectTypes": ["MOVIE"], "monetizationTypes": ["FREE", "ADS"]}
    film, dopo = [], None
    while len(film) < quanti:
        d = jw(STREAM, {"country": "IT", "language": "it", "first": 100, "after": dopo,
                        "f": filtro})
        pagina = d["popularTitles"]
        for e in pagina["edges"]:
            n = e["node"]
            c = n.get("content") or {}
            offerte = scegli(n)
            if not offerte:
                continue
            film.append({
                "id": n["id"], "titolo": c.get("title"), "titolo_originale": c.get("originalTitle"),
                "anno": c.get("originalReleaseYear"), "durata": c.get("runtime"),
                "trama": c.get("shortDescription") or "",
                "genere": ", ".join(GENERI.get(g["shortName"], "") for g in (c.get("genres") or [])[:2]).strip(", "),
                "regia": ", ".join(x["name"] for x in (c.get("credits") or [])[:2]),
                "imdb": (c.get("externalIds") or {}).get("imdbId"),
                "poster": poster(c.get("posterUrl")),
                "piattaforme": [{"nome": k, "link": v} for k, v in offerte.items()],
            })
        if not pagina["pageInfo"]["hasNextPage"]:
            break
        dopo = pagina["pageInfo"]["endCursor"]
    return film


# ---------- IMDb come riserva per locandine (e id) ----------
IMDB_SUGG = "https://v2.sg.media-imdb.com/suggestion/{l}/{q}.json"


def _imdb_suggerimenti(testo: str) -> list[dict]:
    testo = testo.strip().lower()
    url = IMDB_SUGG.format(l=urllib.parse.quote((norm(testo) or "x")[0]), q=urllib.parse.quote(testo))
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        return json.load(r).get("d", [])


def _img_piccola(url: str | None) -> str | None:
    # le immagini IMDb sono enormi: chiedo una versione larga 380 px
    return re.sub(r"\._V1_.*\.jpg$", "._V1_QL75_UX380_.jpg", url) if url else None


def riserva_imdb(f: dict, cache: dict) -> None:
    """Completa locandina (e id IMDb) dove JustWatch non li ha dati."""
    if f.get("poster"):
        return
    if f.get("imdb"):
        chiave = "id|" + f["imdb"]
    else:
        chiave = f"t|{norm(f['titolo'])}|{f.get('anno') or ''}"
    if chiave not in cache:
        try:
            risultati = _imdb_suggerimenti(f["imdb"] or f["titolo"])
        except Exception:
            return  # errore di rete: non lo metto in cache, riprovo domani
        trovato = None
        if f.get("imdb"):
            trovato = next((x for x in risultati if x.get("id") == f["imdb"]), None)
        else:
            film = [x for x in risultati if x.get("qid") in ("movie", "tvMovie")]
            if film:
                x = film[0]
                stesso_titolo = norm(x.get("l", "")) == norm(f["titolo"])
                anno_ok = f.get("anno") and x.get("y") and abs(x["y"] - f["anno"]) <= (1 if stesso_titolo else 0)
                primo = risultati[0] is x
                if (stesso_titolo and (anno_ok or not f.get("anno"))) or (anno_ok and primo):
                    trovato = x
        cache[chiave] = {"imdb": trovato["id"], "poster": _img_piccola((trovato.get("i") or {}).get("imageUrl"))} if trovato else None
    r = cache[chiave]
    if r:
        f["imdb"] = f.get("imdb") or r["imdb"]
        f["poster"] = r["poster"]


# ---------- voti IMDb ----------
def voti_imdb(ids: set[str]) -> dict[str, tuple[float, int]]:
    f = scarica(IMDB_RATINGS, CACHE / "title.ratings.tsv.gz", max_ore=20)
    voti = {}
    if not f:
        return voti
    with gzip.open(f, "rt", encoding="utf-8") as fh:
        next(fh)
        for riga in fh:
            tid, _, resto = riga.partition("\t")
            if tid in ids:
                media, n = resto.split("\t")
                voti[tid] = (float(media), int(n))
    return voti


def main() -> None:
    CACHE.mkdir(exist_ok=True)
    adesso = a_ora_italiana(dt.datetime.now(dt.timezone.utc))
    oggi = (adesso - dt.timedelta(hours=5)).date()
    giorni = [oggi, oggi + dt.timedelta(days=1)]

    print("Guida TV...")
    tv = film_in_tv(giorni)
    print(f"  {len(tv)} film in TV")

    cache_file = CACHE / "abbinamenti.json"
    cache = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {}
    print("Locandine e id IMDb per i film in TV...")
    with cf.ThreadPoolExecutor(4) as ex:
        risultati = list(ex.map(lambda f: cerca_jw(f["titolo"], f["anno"], cache), tv))
    confermati = []
    for f, r in zip(tv, risultati):
        if not f.pop("sicuro") and not (r and r["titolo_uguale"]):
            continue  # candidato non riconosciuto come film: scartato
        r = dict(r or {"imdb": None, "poster": None})
        if not f["anno"] and r.get("anno_jw"):
            f["anno"] = r["anno_jw"]
        r.pop("anno_jw", None); r.pop("titolo_uguale", None)
        f.update(r)
        confermati.append(f)
    tv = confermati
    print(f"  {len(tv)} film confermati")
    cache_file.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

    print("Film gratis in streaming...")
    try:
        stream = film_in_streaming()
    except Exception as e:
        print(f"  ! JustWatch non risponde: {e}", file=sys.stderr)
        stream = []
    print(f"  {len(stream)} film gratis in streaming")
    print("Film inclusi in Prime Video...")
    try:
        prime = film_in_streaming(600, {"objectTypes": ["MOVIE"], "packages": ["prv", "pva"],
                                        "monetizationTypes": ["FLATRATE"]}, offerte_prime)
    except Exception as e:
        print(f"  ! JustWatch (Prime) non risponde: {e}", file=sys.stderr)
        prime = []
    print(f"  {len(prime)} film in Prime Video")
    per_id = {f["id"]: f for f in stream}
    for f in prime:
        if f["id"] in per_id:  # già gratis altrove: aggiungo solo il pulsante Prime
            per_id[f["id"]]["piattaforme"] += f["piattaforme"]
        else:
            stream.append(f)
            per_id[f["id"]] = f

    # «Nuovo»: non c'era nell'elenco dell'aggiornamento precedente (di un altro giorno)
    prec_file = CACHE / "streaming_precedente.json"
    prec = json.loads(prec_file.read_text(encoding="utf-8")) if prec_file.exists() else {}
    if prec.get("giorno") != oggi.isoformat():
        ieri_ids = set(prec.get("ids_oggi", []))
        prec = {"giorno": oggi.isoformat(), "ids_ieri": sorted(ieri_ids), "ids_oggi": [f["id"] for f in stream]}
        prec_file.write_text(json.dumps(prec), encoding="utf-8")
    ieri_ids = set(prec.get("ids_ieri", []))
    for f in stream:
        f["nuovo"] = bool(ieri_ids) and f["id"] not in ieri_ids

    mancanti = [f for f in tv + stream if not f.get("poster")]
    if mancanti:
        print(f"Locandine mancanti: {len(mancanti)}, le cerco su IMDb...")
        cache_imdb_file = CACHE / "imdb_locandine.json"
        cache_imdb = json.loads(cache_imdb_file.read_text(encoding="utf-8")) if cache_imdb_file.exists() else {}
        with cf.ThreadPoolExecutor(4) as ex:
            list(ex.map(lambda f: riserva_imdb(f, cache_imdb), mancanti))
        cache_imdb_file.write_text(json.dumps(cache_imdb, ensure_ascii=False), encoding="utf-8")
        print(f"  trovate: {sum(1 for f in mancanti if f.get('poster'))}")

    print("Voti IMDb...")
    ids = {f["imdb"] for f in tv + stream if f.get("imdb")}
    voti = voti_imdb(ids)
    for f in tv + stream:
        v = voti.get(f.get("imdb") or "")
        f["voto"], f["voti"] = (v if v else (None, None))

    dati = {
        "aggiornato": adesso.strftime("%d/%m/%Y %H:%M"),
        "giorni": [g.isoformat() for g in giorni],
        "tv": tv, "streaming": stream,
    }
    modello = (QUI / "modello.html").read_text(encoding="utf-8")
    js = json.dumps(dati, ensure_ascii=False).replace("</", "<\\/")
    (QUI / "index.html").write_text(modello.replace("/*DATI*/null", js), encoding="utf-8")
    print(f"Fatto: {QUI / 'index.html'}  (voti trovati: {len(voti)}/{len(ids)})")


if __name__ == "__main__":
    if sys.stdout is None:  # avviato senza finestra (attività pianificata): scrivo in un log
        CACHE.mkdir(exist_ok=True)
        sys.stdout = sys.stderr = open(CACHE / "ultimo-aggiornamento.log", "w", encoding="utf-8")
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        raise
