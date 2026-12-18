"""The Panelhouse feed: Home's rows, the connect routes, and the hub in front of Suwayomi.

Every REFRESH_HOURS this rebuilds feed.json from Suwayomi: rows built from the
installed sources' Popular and Latest listings (plus DISCOVER_SOURCE's genre
filters when it's installed), with covers mirrored to disk. A small HTTP
server serves feed.json and img/ so the phone makes one fast request instead
of ~20 live scrapes queued behind the downloader. Trending Now items also
carry an AniList score/genre subtitle.
"""
import base64
import io
import json
import os
import re
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

import hub
import connect
from connect import SERVER_NAME, ConnectRoutes, Pairing
from console import Console
from dedupe import Deduper, source_rank, title_key

SUWAYOMI_URL = os.environ.get("SUWAYOMI_URL", "http://suwayomi:4567").rstrip("/")
AUTH = base64.b64encode(f"{os.environ['AUTH_USERNAME']}:{os.environ['AUTH_PASSWORD']}".encode()).decode()
DATA_DIR = os.environ.get("DATA_DIR", "/data")
PORT = int(os.environ.get("PORT", "4580"))
REFRESH_HOURS = float(os.environ.get("REFRESH_HOURS", "6"))
RETRY_MINUTES = float(os.environ.get("RETRY_MINUTES", "15"))
# Refuse to publish a build with less than this share of the previous feed's items
MIN_KEEP_SHARE = float(os.environ.get("MIN_KEEP_SHARE", "0.25"))
WARM_MAX_AGE_HOURS = float(os.environ.get("WARM_MAX_AGE_HOURS", "20"))
DEDUPE_MINUTES = float(os.environ.get("DEDUPE_MINUTES", "5"))
# A server without sources yet publishes an empty feed and looks again this often, to pick up the first installs
EMPTY_MINUTES = float(os.environ.get("EMPTY_MINUTES", "5"))
# Suwayomi starts slower than the feed: until this long after starting, a failed build is retried in 30 s
STARTUP_SECONDS = 600
STARTED = time.time()
DEDUPE_DRY_RUN = os.environ.get("DEDUPE_DRY_RUN", "true").lower() != "false"
# Comma-separated; Back Room adds "all" for multi-language adult sources
SOURCE_LANGS = [lang.strip() for lang in os.environ.get("SOURCE_LANG", "en").split(",") if lang.strip()]
# Back Room: curated rows must also carry one of these Weeb Central tags
# (its "Adult Content" flag alone includes mature-but-not-explicit series)
EXPLICIT_TAGS = [t.strip() for t in os.environ.get("EXPLICIT_TAGS", "").split(",") if t.strip()]
# A second server (Back Room): drop anything already in the first one's library. A path to the first server's
# data/feed/library-titles.json, mounted read-only (or a URL that serves that list)
EXCLUDE_TITLES_URL = os.environ.get("EXCLUDE_TITLES_URL", "")
# Copycat sites, the empty local source, and sources the user rejected (Mangago) never feed rows
SKIP_SOURCES = [s.strip() for s in os.environ.get("SKIP_SOURCES", "Local source,Bbato,Mangago").split(",") if s.strip()]
SOURCE_NAME = os.environ.get("DISCOVER_SOURCE", "Weeb Central")
# Curated rows' "Adult Content" filter: "False" for Panelhouse, "True" (adult only) for Back Room
ADULT_CONTENT = os.environ.get("ADULT_CONTENT", "False")
USER_AGENT = "panelhouse-server/1.0 (+https://github.com/RogerSquare/panelhouse-server)"

HERO_ITEMS = 20
ROW_PAGES = 2  # ~64 items, so rows stay full after the extension hides library series
ROW_LIMIT = 96  # merged rows hold several sources' picks
# Sources that are all (or nearly all) webtoons, plus genre tags that mark one
WEBTOON_SOURCES = ["Webtoons.com", "Asura Scans", "Flame Comics", "Vortex Scans", "Manhua Plus",
                   "Hive Scans", "Drake Scans", "Tapas"]
WEBTOON_GENRES = {"manhwa", "manhua", "webtoon", "webtoons", "long strip", "web comic", "full color"}
GENRE_ALIASES = {"sci fi": {"sci fi", "scifi", "science fiction"}, "historical": {"historical", "history"},
                 "sports": {"sports", "sport"}}
COVER_MAX_H = 900

GENRES = ["Action", "Adventure", "Comedy", "Drama", "Fantasy", "Mystery", "Romance",
          "Sci-fi", "Slice of Life", "Supernatural", "Horror", "Psychological",
          "Sports", "Historical"]

ROWS = [
    # Same large portrait tiles as Most Popular; the user preferred them to banner art
    {"key": "hero", "title": "Trending Now", "style": "singleRowLarge", "sort": "Popularity", "ongoing": True,
     "subtitles": True, "merge": "POPULAR"},
    {"key": "new", "title": "Newly Added", "style": "singleRowNormal", "sort": "Recently Added", "merge": "LATEST"},
    {"key": "popular", "title": "Most Popular", "style": "singleRowLarge", "sort": "Popularity", "merge": "POPULAR"},
    # Other sources don't say whether a series has an anime, so this row stays Weeb Central only
    {"key": "anime", "title": "Now an Anime", "style": "singleRowNormal", "sort": "Popularity", "anime": True},
    # Webtoons: Korean manhwa and Chinese manhua (vertical-scroll, usually full color)
    {"key": "webtoonPopular", "title": "Popular Webtoons", "style": "singleRowNormal", "sort": "Popularity",
     "types": ["Manhwa", "Manhua"], "merge": "POPULAR", "webtoon": True},
    {"key": "webtoonNew", "title": "New Webtoons", "style": "singleRowNormal", "sort": "Recently Added",
     "types": ["Manhwa", "Manhua"], "merge": "LATEST", "webtoon": True},
] + [{"key": "genre" + "".join(c for c in g if c.isalpha()), "title": g, "style": "singleRowNormal",
      "sort": "Popularity", "tag": g, "merge": "POPULAR"} for g in GENRES]


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def http_json(url, body=None, headers=None, timeout=90):
    req = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None,
                                 {"Content-Type": "application/json", "Accept": "application/json",
                                  "User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def http_bytes(url, headers=None, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def gql(query, variables=None):
    body = http_json(SUWAYOMI_URL + "/api/graphql", {"query": query, "variables": variables or {}},
                     {"Authorization": "Basic " + AUTH})
    if body.get("errors"):
        raise RuntimeError(body["errors"])
    return body["data"]


# ---------------------------------------------------------------- rows

def find_source():
    """The curated source (id, name), or (None, "") when it isn't installed: rows then come from the other sources alone."""
    nodes = gql("{ sources { nodes { id displayName } } }")["sources"]["nodes"]
    return next(((n["id"], n["displayName"]) for n in nodes if n["displayName"].startswith(SOURCE_NAME)), (None, ""))


def excluded_titles():
    if not EXCLUDE_TITLES_URL:
        return set()
    try:
        if EXCLUDE_TITLES_URL.startswith(("http://", "https://")):
            titles = http_json(EXCLUDE_TITLES_URL, timeout=20)
        else:  # a path: the other server's library-titles.json, mounted read-only (the feed port doesn't serve it)
            with open(EXCLUDE_TITLES_URL, encoding="utf-8") as f:
                titles = json.load(f)
        return {title_key(t) for t in titles}
    except Exception as e:
        # Never publish a Back Room feed that might show Panelhouse series
        raise RuntimeError(f"exclude list unavailable ({EXCLUDE_TITLES_URL}): {e}")


def source_filters(source_id):
    data = gql("""query($id: LongString!) { source(id: $id) { filters { __typename
        ... on SelectFilter { name values }
        ... on GroupFilter { name filters { ... on CheckBoxFilter { name } ... on TriStateFilter { name } } } } } }""",
               {"id": source_id})
    return [{"type": f["__typename"], "name": f.get("name", ""), "values": f.get("values") or [],
             "children": [c.get("name", "") for c in f.get("filters") or []]}
            for f in data["source"]["filters"]]


def filter_changes(filters, row):
    # Matched by name, like the extension: a missing filter is skipped, never misapplied
    def select(name, value):
        for i, f in enumerate(filters):
            if f["type"] == "SelectFilter" and f["name"] == name and value in f["values"]:
                return [{"position": i, "selectState": f["values"].index(value)}]
        return []

    def group(name, child, change):
        for i, f in enumerate(filters):
            if f["type"] == "GroupFilter" and f["name"] == name and child in f["children"]:
                return [{"position": i, "groupChange": {"position": f["children"].index(child), **change}}]
        return []

    return (select("Sort", row["sort"]) + select("Adult Content", ADULT_CONTENT)
            + (select("Anime Adaptation", "True") if row.get("anime") else [])
            + (group("Series Status", "Ongoing", {"checkBoxState": True}) if row.get("ongoing") else [])
            + (group("Tags", row["tag"], {"triState": "INCLUDE"}) if row.get("tag") else [])
            + [change for kind in row.get("types", []) for change in group("Series Type", kind, {"checkBoxState": True})])


def other_sources(curated_id):
    """Every other installed source in SOURCE_LANG, so new extensions get rows (and pre-fetching) automatically."""
    nodes = gql("{ sources { nodes { id displayName lang supportsLatest } } }")["sources"]["nodes"]
    return [n for n in nodes if n["id"] != curated_id and n["lang"] in SOURCE_LANGS
            and "unoriginal" not in n["displayName"].lower()
            and not any(n["displayName"].startswith(skip) for skip in SKIP_SOURCES)]


def fetch_listing(source, kind):
    """A source's own Popular or Latest listing (no curated filters)."""
    mangas, seen = [], set()
    for page in range(1, ROW_PAGES + 1):
        data = gql("""mutation($s: LongString!, $t: FetchSourceMangaType!, $p: Int!) {
            fetchSourceManga(input: { source: $s, type: $t, page: $p }) {
                hasNextPage mangas { id title thumbnailUrl } } }""",
                   {"s": source["id"], "t": kind, "p": page})["fetchSourceManga"]
        for m in data["mangas"]:
            if m["id"] not in seen:
                seen.add(m["id"])
                mangas.append({**m, "sourceName": source["displayName"]})
        if not data["hasNextPage"]:
            break
    return mangas


def tag_key(tag):
    return re.sub(r"[^a-z0-9]+", " ", tag.lower()).strip()


def genres_of(ids):
    """Suwayomi genre tags per manga id; empty until the series has been fetched once."""
    out = {}
    for i in range(0, len(ids), 200):
        nodes = gql("query($ids: [Int!]) { mangas(filter: { id: { in: $ids } }) { nodes { id genre } } }",
                    {"ids": ids[i:i + 200]})["mangas"]["nodes"]
        out.update({n["id"]: {tag_key(g) for g in n["genre"] or []} for n in nodes})
    return out


def wants(row, manga, genres):
    tags = genres.get(manga["id"], set())
    if row.get("webtoon"):
        return any(manga["sourceName"].startswith(w) for w in WEBTOON_SOURCES) or bool(tags & WEBTOON_GENRES)
    if row.get("tag"):
        key = tag_key(row["tag"])
        return bool(tags & GENRE_ALIASES.get(key, {key}))
    return True


def merge_ranked(lists, limit):
    """Interleave ranked lists by position, one series per normalized title.

    Order: each list's #1, then each list's #2, ..., in list order (the
    curated source first). When two sources list the same series, the
    higher-priority source's copy is kept (official first, then the dedupe
    priority order), in the earliest position either copy reached.
    """
    ranked = sorted(((rank, i, source_rank(m["sourceName"]), m)
                     for i, lst in enumerate(lists) for rank, m in enumerate(lst)), key=lambda t: (t[0], t[1]))
    picked, slot = [], {}
    for _, _, prio, m in ranked:
        key = title_key(m["title"])
        if key not in slot:
            slot[key] = len(picked)
            picked.append((prio, m))
        elif prio < picked[slot[key]][0]:
            picked[slot[key]] = (prio, m)
    return [m for _, m in picked][:limit]


def tag_include(filters, tag):
    for i, f in enumerate(filters):
        if f["type"] == "GroupFilter" and f["name"] == "Tags" and tag in f["children"]:
            return [{"position": i, "groupChange": {"position": f["children"].index(tag), "triState": "INCLUDE"}}]
    return []


def fetch_row(source_id, filters, row):
    if source_id is None:
        return []
    if EXPLICIT_TAGS:
        # Included tags are ANDed by Weeb Central, so "any explicit tag" is one
        # query per tag, interleaved; a genre row ANDs its genre with each
        lists = [fetch_filtered(source_id, filters, row, extra_tag) for extra_tag in EXPLICIT_TAGS]
        mangas, seen = [], set()
        for rank in range(max(map(len, lists), default=0)):
            for lst in lists:
                if rank < len(lst) and lst[rank]["id"] not in seen:
                    seen.add(lst[rank]["id"])
                    mangas.append(lst[rank])
        return mangas
    return fetch_filtered(source_id, filters, row)


def fetch_filtered(source_id, filters, row, extra_tag=None):
    changes = filter_changes(filters, row) + (tag_include(filters, extra_tag) if extra_tag else [])
    mangas, seen = [], set()
    for page in range(1, ROW_PAGES + 1):
        data = gql("""mutation($s: LongString!, $p: Int!, $f: [FilterChangeInput!]) {
            fetchSourceManga(input: { source: $s, type: SEARCH, page: $p, query: "", filters: $f }) {
                hasNextPage mangas { id title thumbnailUrl } } }""",
                   {"s": source_id, "p": page, "f": changes})["fetchSourceManga"]
        for m in data["mangas"]:
            if m["id"] not in seen:
                seen.add(m["id"])
                mangas.append(m)
        if not data["hasNextPage"]:
            break
    return mangas


# ---------------------------------------------------------------- metadata

def anilist_lookup(titles):
    """One batched query; Page() returns [] on a miss where Media() 404s the batch."""
    if not titles:
        return {}
    aliases = " ".join(
        f"m{i}: Page(perPage: 1) {{ media(search: {json.dumps(t)}, type: MANGA, sort: SEARCH_MATCH) "
        f"{{ averageScore genres }} }}"
        for i, t in enumerate(titles))
    try:
        data = http_json("https://graphql.anilist.co", {"query": f"query {{ {aliases} }}"}).get("data") or {}
    except Exception as e:
        log(f"anilist failed: {e}")
        return {}
    out = {}
    for i, t in enumerate(titles):
        media = ((data.get(f"m{i}") or {}).get("media") or [None])[0]
        if media:
            out[t] = media
    return out


def anilist_ids(titles):
    """AniList id per title, for duplicate matching across sources; None when unsure.

    Only trusted when the query title is one of the match's own titles or
    synonyms, so an obscure title can't collapse into a popular series.
    """
    out = {}
    for start in range(0, len(titles), 20):
        batch = titles[start:start + 20]
        aliases = " ".join(
            f"m{i}: Page(perPage: 1) {{ media(search: {json.dumps(t)}, type: MANGA, sort: SEARCH_MATCH) "
            f"{{ id title {{ romaji english native }} synonyms }} }}" for i, t in enumerate(batch))
        try:
            data = http_json("https://graphql.anilist.co", {"query": f"query {{ {aliases} }}"}).get("data") or {}
        except Exception as e:
            log(f"anilist ids failed: {e}")
            return out  # unresolved titles retry next pass
        for i, t in enumerate(batch):
            media = ((data.get(f"m{i}") or {}).get("media") or [None])[0]
            names = {title_key(n) for n in [*(media or {}).get("title", {}).values(), *(media or {}).get("synonyms", [])] if n}
            out[t] = media["id"] if media and title_key(t) in names else None
        time.sleep(1)  # AniList allows ~90 requests/min
    return out


# ---------------------------------------------------------------- images

def suwayomi_image(path):
    return http_bytes(SUWAYOMI_URL + "/" + path.lstrip("/"), {"Authorization": "Basic " + AUTH})


def mirror_cover(manga, max_age_days=7):
    """Cover saved locally so the phone never waits on Suwayomi or the site for art."""
    rel = f"img/c/{manga['id']}.jpg"
    dest = os.path.join(DATA_DIR, rel)
    if os.path.exists(dest) and time.time() - os.path.getmtime(dest) < max_age_days * 86400:
        return rel
    if not manga.get("thumbnailUrl"):
        return None
    try:
        img = Image.open(io.BytesIO(suwayomi_image(manga["thumbnailUrl"]))).convert("RGB")
        if img.height > COVER_MAX_H:
            img = img.resize((round(img.width * COVER_MAX_H / img.height), COVER_MAX_H), Image.LANCZOS)
        save_jpeg(img, dest, 85)
        return rel
    except Exception as e:
        log(f"cover {manga['id']} failed: {e}")
        return None


def save_jpeg(img, dest, quality):
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".tmp"
    img.save(tmp, "JPEG", quality=quality, optimize=True, progressive=True)
    os.replace(tmp, dest)


# ---------------------------------------------------------------- build

def build_feed():
    started = time.time()
    source_id, curated_name = find_source()
    filters = source_filters(source_id) if source_id else []
    excluded = excluded_titles()

    # Every other installed source contributes its own Popular and Latest
    # listings, merged into the curated categories instead of rows of its own
    pool = {"POPULAR": [], "LATEST": []}
    others = other_sources(source_id)
    for src in others:
        for kind in pool:
            if kind == "LATEST" and not src["supportsLatest"]:
                continue
            # Cloudflare-protected sources (via FlareSolverr) often time out on the first
            # request while the challenge is solved, then work with the cached clearance
            for attempt in (1, 2):
                try:
                    pool[kind].append(fetch_listing(src, kind))
                    break
                except Exception as e:
                    if attempt == 2:
                        log(f"listing {src['displayName']} {kind} failed: {str(e).splitlines()[0][:200]}")
    genres = genres_of(list({m["id"] for lists in pool.values() for lst in lists for m in lst}))

    sources = [{"id": str(src["id"]), "name": src["displayName"], "supportsLatest": bool(src["supportsLatest"])}
               for src in others]
    if source_id:
        sources.insert(0, {"id": str(source_id), "name": curated_name, "supportsLatest": True})

    rows_out = []
    for row in ROWS:
        try:
            curated = [{**m, "sourceName": curated_name} for m in fetch_row(source_id, filters, row)]
        except Exception as e:
            log(f"row {row['key']} failed: {e}")
            continue
        extra = [[m for m in lst if wants(row, m, genres)] for lst in pool.get(row.get("merge"), [])]
        mangas = merge_ranked([[m for m in lst if title_key(m["title"]) not in excluded] for lst in [curated, *extra]],
                              HERO_ITEMS if row.get("subtitles") else ROW_LIMIT)
        if not mangas:
            continue  # e.g. Now an Anime with no curated source installed
        items = []
        if row.get("subtitles"):
            candidates = mangas[:HERO_ITEMS]
            meta = anilist_lookup([m["title"] for m in candidates])
            for m in candidates:
                image = mirror_cover(m)
                if not image:
                    continue
                info = meta.get(m["title"], {})
                score = f"★ {info['averageScore']}%" if info.get("averageScore") else ""
                items.append({"id": str(m["id"]), "title": m["title"], "image": image,
                              "subtitle": " · ".join([s for s in [score, *(info.get("genres") or [])[:3]] if s])})
        else:
            for m in mangas:
                image = mirror_cover(m)
                if image:
                    items.append({"id": str(m["id"]), "title": m["title"], "image": image})
        rows_out.append({"key": row["key"], "title": row["title"], "style": row["style"], "items": items})
        log(f"row {row['key']}: {len(items)} items "
            f"({sum(1 for m in mangas if m['sourceName'] != curated_name)} from other sources)")

    # Browse All Series: pool series that no other row shows, so the row is all
    # fresh picks; its View More pages through every source live on the phone
    hidden = excluded | {title_key(item["title"]) for row in rows_out for item in row["items"]}
    browse = merge_ranked([[m for m in lst if title_key(m["title"]) not in hidden]
                           for kind in ("POPULAR", "LATEST") for lst in pool[kind]], ROW_LIMIT)
    browse_items = []
    for m in browse:
        image = mirror_cover(m)
        if image:
            browse_items.append({"id": str(m["id"]), "title": m["title"], "image": image})
    if browse_items:
        rows_out.append({"key": "browse", "title": "Browse All Series", "style": "singleRowNormal",
                         "items": browse_items})
        log(f"row browse: {len(browse_items)} items")

    # A network outage makes every source fail at once; publishing that (and pruning
    # covers against it) blanked the home page for hours. Keep the last good feed.
    total = sum(len(r["items"]) for r in rows_out)
    previous = previous_feed_items()
    if total == 0 and not sources:
        pass  # a new server with no sources yet: an empty feed, so the app can say so instead of failing
    elif total == 0 or total < MIN_KEEP_SHARE * previous:
        raise RuntimeError(f"build produced {total} items (previous feed had {previous}); keeping the previous feed")

    feed = {"version": 1, "generatedAt": int(time.time()), "sourceId": str(source_id), "rows": rows_out,
            # The extension pages through these live for Browse All and View More
            "sources": sources, "rowPages": ROW_PAGES,
            # Back Room: Panelhouse's library, so live pages hide it too
            "excludeTitles": sorted(excluded)}
    tmp = os.path.join(DATA_DIR, "feed.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(feed, f, ensure_ascii=False)
    os.replace(tmp, os.path.join(DATA_DIR, "feed.json"))
    log(f"feed built in {time.time() - started:.0f}s: {sum(len(r['items']) for r in rows_out)} items")
    # Pool series not yet in a row still get pre-fetched, so their genres are
    # known and they can land in genre rows on the next build
    pool_row = {"key": "_pool", "items": [{"id": str(m["id"])} for lists in pool.values() for lst in lists for m in lst]}
    prune_covers({item["id"] for row in rows_out for item in row["items"]})
    return rows_out + [pool_row]


def prune_covers(keep_ids):
    """Delete mirrored covers no row uses, e.g. after a source is uninstalled or skipped."""
    cover_dir = os.path.join(DATA_DIR, "img", "c")
    removed = 0
    for name in os.listdir(cover_dir) if os.path.isdir(cover_dir) else []:
        if name.endswith(".jpg") and name[:-4] not in keep_ids:
            os.remove(os.path.join(cover_dir, name))
            removed += 1
    if removed:
        log(f"pruned {removed} unused covers")


def warm_series(rows):
    """Have Suwayomi fetch details + chapter lists for every feed series ahead of time.

    Browse results are stubs (no description, no chapters), so opening one on the
    phone waited on two live scrapes queued behind the downloader. Hero and top
    rows go first; series refreshed within WARM_MAX_AGE_HOURS are skipped.
    """
    ordered = list(dict.fromkeys(int(item["id"]) for row in rows for item in row["items"]))
    details, chapters = {}, {}
    for i in range(0, len(ordered), 200):
        nodes = gql("query($ids: [Int!]) { mangas(filter: { id: { in: $ids } }) { nodes { id lastFetchedAt chaptersLastFetchedAt } } }",
                    {"ids": ordered[i:i + 200]})["mangas"]["nodes"]
        details.update({n["id"]: int(n["lastFetchedAt"] or 0) for n in nodes})
        chapters.update({n["id"]: int(n["chaptersLastFetchedAt"] or 0) for n in nodes})
    # Details and chapters age separately (opening a series on the phone fetches details alone)
    cutoff = time.time() - WARM_MAX_AGE_HOURS * 3600
    stale = [mid for mid in ordered if details.get(mid, 0) < cutoff or chapters.get(mid, 0) < cutoff]
    started, warmed = time.time(), 0
    for n, mid in enumerate(stale, 1):
        try:
            if details.get(mid, 0) < cutoff:
                gql("mutation($id: Int!) { fetchManga(input: { id: $id }) { manga { id } } }", {"id": mid})
            if chapters.get(mid, 0) < cutoff:
                gql("mutation($id: Int!) { fetchChapters(input: { mangaId: $id }) { chapters { id } } }", {"id": mid})
            warmed += 1
        except Exception as e:
            log(f"warm {mid} failed: {e}")
        if n % 50 == 0:
            log(f"warming: {n}/{len(stale)} in {time.time() - started:.0f}s")
    log(f"warmed {warmed}/{len(stale)} series ({len(ordered) - len(stale)} already fresh) in {time.time() - started:.0f}s")
    return warmed


def starting(error):
    """Suwayomi isn't up yet, shortly after the stack started: not worth a traceback."""
    return time.time() - STARTED < STARTUP_SECONDS and isinstance(error, (urllib.error.URLError, ConnectionError))


def backup_loop(accounts):
    """A copy of hub.db each day (see hub.BACKUP_DAYS), checked hourly so a restart never skips a day."""
    while True:
        try:
            accounts.backup()
        except Exception:
            log("hub.db copy failed:\n" + traceback.format_exc())
        time.sleep(3600)


def dedupe_loop():
    deduper = Deduper(gql, anilist_ids, DATA_DIR, log, DEDUPE_DRY_RUN)
    while True:
        try:
            deduper.run()
        except Exception as e:
            if not starting(e):
                log("dedupe failed:\n" + traceback.format_exc())
        time.sleep(DEDUPE_MINUTES * 60)


def previous_feed_items():
    try:
        with open(os.path.join(DATA_DIR, "feed.json"), encoding="utf-8") as f:
            return sum(len(r["items"]) for r in json.load(f)["rows"])
    except (OSError, ValueError, KeyError):
        return 0


def builder_loop():
    while True:
        delay = REFRESH_HOURS * 3600
        try:
            rows = build_feed()
            if warm_series(rows):
                # Newly fetched series now have genres; rebuild so they show up in genre rows
                build_feed()
            if not any(row["items"] for row in rows if row["key"] != "_pool"):
                delay = EMPTY_MINUTES * 60  # no sources yet: look again soon after the first are installed
        except Exception as e:
            if starting(e):
                log("waiting for Suwayomi to start")
                delay = 30
            else:
                log("build failed:\n" + traceback.format_exc())
                # Don't wait a full refresh cycle to recover from an outage
                delay = RETRY_MINUTES * 60
        time.sleep(delay)


# The only files this port serves, without a login: Home's rows and their covers (the sources' popular lists, not
# the library). Everything else in DATA_DIR stays private: the library's titles, the duplicates history, any
# database kept there. No folder lists.
PUBLIC_FILES = re.compile(r"/feed\.json|/img/c/\d+\.jpg")


def is_public(path):
    return bool(PUBLIC_FILES.fullmatch(urllib.parse.unquote(path.split("?", 1)[0].split("#", 1)[0])))


class FeedHandler(ConnectRoutes, SimpleHTTPRequestHandler):
    pairing = None  # set at start: Pairing(Hub)

    def do_GET(self):
        if self.handle_connect_get():
            return
        if not is_public(self.path):
            self.send_error(404)
            return
        super().do_GET()

    def do_HEAD(self):
        if not is_public(self.path):
            self.send_error(404)
            return
        super().do_HEAD()

    def do_POST(self):
        if not self.handle_connect_post():
            self.send_error(405)

    def end_headers(self):
        # Images are immutable per manga id; feed.json changes every rebuild; the connect pages are never kept
        if self.path.startswith(("/connect", "/admin")):
            cache = "no-store"
        else:
            cache = "no-cache" if self.path.startswith("/feed.json") else "max-age=86400"
        self.send_header("Cache-Control", cache)
        super().end_headers()

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    os.makedirs(DATA_DIR, exist_ok=True)
    accounts = hub.Hub(hub.HUB_DB, os.environ["AUTH_USERNAME"], os.environ["AUTH_PASSWORD"])
    FeedHandler.pairing = Pairing(accounts)
    connect.settings.hub = accounts
    hub.serve(accounts, SERVER_NAME, Console(accounts, data_dir=DATA_DIR, dedupe_dry_run=DEDUPE_DRY_RUN))
    log(f"hub on :{hub.HUB_PORT} in front of {hub.HUB_UPSTREAM}; people in {hub.HUB_DB}; console at {hub.CONSOLE}/")
    threading.Thread(target=builder_loop, daemon=True).start()
    threading.Thread(target=dedupe_loop, daemon=True).start()
    threading.Thread(target=backup_loop, args=(accounts,), daemon=True).start()
    log(f"serving {DATA_DIR} on :{PORT}; refresh every {REFRESH_HOURS}h; dedupe every {DEDUPE_MINUTES}m"
        f"{' (dry run)' if DEDUPE_DRY_RUN else ''}")
    ThreadingHTTPServer(("0.0.0.0", PORT), partial(FeedHandler, directory=DATA_DIR)).serve_forever()
