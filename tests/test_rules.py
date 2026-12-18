"""What devices may send through the hub (hub.device_may_send): the app's own requests pass, and every way found
to slip something else past the checks is refused. python tests/test_rules.py  (or pass the folder holding the
server code)"""
import json, os, sys

sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import hub

fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {detail}"))
    if not ok:
        fails.append(name)


def send(role, query, variables=None, **extra):
    body = {"query": query, "variables": variables if variables is not None else {}, **extra}
    return hub.device_may_send(role, "POST", "/api/graphql", json.dumps(body).encode())


# The Panelhouse app's documents (Panelhouse/Services/Queries.swift), as it sends them
APP_QUERIES = {
    "About": "query About { aboutServer { name version } }",
    "Library": """query Library($ids: [Int!]!) {
  mangas(filter: { id: { in: $ids } }, orderBy: TITLE) {
    nodes {
      id title thumbnailUrl unreadCount downloadCount status inLibrary
      latestUploadedChapter { uploadDate }
      lastReadChapter { id name lastReadAt }
      firstUnreadChapter { id name }
      chapters { totalCount }
    }
  }
}""",
    "ServerLibrary": "query ServerLibrary { mangas(condition: { inLibrary: true }) { nodes { id } } }",
    "Updates": """query Updates($ids: [Int!]!, $offset: Int!, $first: Int!) {
  chapters(filter: { mangaId: { in: $ids } }, orderBy: UPLOAD_DATE, orderByType: DESC,
           offset: $offset, first: $first) {
    nodes {
      id name chapterNumber uploadDate isRead mangaId
      manga { id title thumbnailUrl }
    }
    pageInfo { hasNextPage }
  }
}""",
    "Manga": """query Manga($id: Int!) {
  manga(id: $id) {
    id title author artist description genre status thumbnailUrl inLibrary initialized realUrl
    source { id displayName lang }
  }
}""",
    "SameTitle": """query SameTitle($pattern: String!) {
  mangas(filter: { title: { likeInsensitive: $pattern } }, first: 100) {
    nodes {
      id title thumbnailUrl source { id displayName lang } chapters { totalCount }
      highestNumberedChapter { chapterNumber }
    }
  }
}""",
    "Chapters": """query Chapters($id: Int!) {
  chapters(condition: { mangaId: $id }, orderBy: SOURCE_ORDER, orderByType: DESC) {
    nodes { id name chapterNumber uploadDate isRead lastPageRead pageCount scanlator sourceOrder }
  }
}""",
    "Sources": "query Sources { sources { nodes { id name lang displayName supportsLatest } } }",
    "Extensions": """query Extensions {
  extensions {
    nodes {
      pkgName name lang versionName isInstalled hasUpdate isObsolete iconUrl
      source { nodes { id name lang displayName supportsLatest } }
    }
  }
}""",
    "Repositories": "query Repositories { settings { extensionRepos } }",
    "RouteProbe": "{ aboutServer { name } }",
}
GUEST_OK = {  # the refresh mutations: they fetch from the sources, they don't change the server
    "FetchManga": "mutation FetchManga($id: Int!) { fetchManga(input: { id: $id }) { manga { id } } }",
    "FetchChapters": "mutation FetchChapters($id: Int!) { fetchChapters(input: { mangaId: $id }) { chapters { id } } }",
    "Pages": "mutation Pages($id: Int!) { fetchChapterPages(input: { chapterId: $id }) { pages } }",
    "SourceManga": """mutation SourceManga($source: LongString!, $type: FetchSourceMangaType!, $page: Int!, $query: String) {
  fetchSourceManga(input: { source: $source, type: $type, page: $page, query: $query }) {
    hasNextPage
    mangas { id title thumbnailUrl inLibrary }
  }
}""",
}
FULL_ONLY = {  # the owner's devices: reading progress, the library, extensions
    "SetRead": """mutation SetRead($ids: [Int!]!, $read: Boolean!) {
  updateChapters(input: { ids: $ids, patch: { isRead: $read } }) { chapters { id } }
}""",
    "SetUnread": """mutation SetUnread($ids: [Int!]!) {
  updateChapters(input: { ids: $ids, patch: { isRead: false, lastPageRead: 0 } }) { chapters { id } }
}""",
    "SetProgress": """mutation SetProgress($id: Int!, $page: Int!) {
  updateChapter(input: { id: $id, patch: { lastPageRead: $page } }) { chapter { id } }
}""",
    "SetInLibrary": """mutation SetInLibrary($id: Int!, $value: Boolean!) {
  updateManga(input: { id: $id, patch: { inLibrary: $value } }) { manga { id } }
}""",
    "FetchExtensions": "mutation FetchExtensions { fetchExtensions(input: {}) { extensions { pkgName } } }",
    "ChangeExtension": """mutation ChangeExtension($id: String!) {
  updateExtension(input: { id: $id, patch: { install: true } }) { extension { pkgName isInstalled } }
}""",
    "SetRepositories": """mutation SetRepositories($repos: [String!]!) {
  setSettings(input: { settings: { extensionRepos: $repos } }) { settings { extensionRepos } }
}""",
}

for name, doc in {**APP_QUERIES, **GUEST_OK}.items():
    check(f"app: {name} (guest)", send("guest", doc, {"id": 1}) == (True, ""), send("guest", doc))
for name, doc in {**APP_QUERIES, **GUEST_OK, **FULL_ONLY}.items():
    check(f"app: {name} (full access)", send("full", doc, {"id": 1}) == (True, ""), send("full", doc))
for name, doc in FULL_ONLY.items():
    check(f"app: {name} refused to a guest", not send("guest", doc)[0])

# A guest slipping in a mutation that isn't a refresh
DELETE = "deleteDownloadedChapters(input: { ids: [1] }) { clientMutationId }"
SNEAKY = {
    "behind a comment with a quote": f'query A {{ aboutServer {{ name }} }} # "\nmutation B {{ {DELETE} }} # "\n',
    "behind a comment ending in \\r": f'query A {{ aboutServer {{ name }} }} # "\rmutation B {{ {DELETE} }} # "\r',
    "after a string with an escaped quote": f'query A {{ mangas(filter: {{ title: {{ like: "\\" # " }} }}) {{ nodes {{ id }} }} }}\nmutation B {{ {DELETE} }}',
    "after a block string": f'query A($s: String = """ " # \\""" """) {{ aboutServer {{ name }} }}\nmutation B {{ {DELETE} }}',
    "second operation": f"query A {{ aboutServer {{ name }} }} mutation B {{ {DELETE} }}",
    "beside a refresh": f"mutation {{ fetchManga(input: {{ id: 1 }}) {{ manga {{ id }} }} {DELETE} }}",
    "named like a refresh (alias)": f"mutation {{ fetchManga: {DELETE} }}",
    "fragment spread": f"mutation {{ ...F }} fragment F on Mutation {{ {DELETE} }}",
    "inline fragment": f"mutation {{ ... on Mutation {{ {DELETE} }} }}",
    "directives and defaults": f'mutation M($a: Int = 1, $o: In = {{ x: "}}" }}) @d(a: {{ b: "}}" }}) {{ {DELETE} }}',
    "subscription": "subscription { downloadChanged { state } }",
    "after a byte order mark": f"\ufeffmutation {{ {DELETE} }}",
    "no spaces": "mutation{deleteDownloadedChapters(input:{ids:[1]}){clientMutationId}}",
    "unreadable (unterminated string)": f'mutation {{ {DELETE} }} "',
    "unreadable (unbalanced)": f"mutation {{ {DELETE} ",
    "type system": "extend type Mutation { x: Int }",
    "empty mutation": "mutation { }",
}
for name, doc in SNEAKY.items():
    check(f"guest refused: {name}", not send("guest", doc, operationName="B" if "B" in doc else None)[0],
          hub.top_level_mutations(doc))

# Not mutations, however they look: guests may send these
for name, doc in {
    "mutation inside a comment": "query { aboutServer { name } } # mutation { deleteDownloadedChapters }",
    "mutation inside a string": 'query Q($s: String = "mutation { x }") { aboutServer { name } }',
    "a field named mutation": "query { mutation: aboutServer { name } }",
    "refresh with an alias": "mutation { first: fetchManga(input: { id: 1 }) { manga { id } } second: fetchChapters(input: { mangaId: 1 }) { chapters { id } } }",
    "refresh with a fragment below the top": "mutation { fetchManga(input: { id: 1 }) { manga { ...M } } } fragment M on MangaType { id title }",
}.items():
    check(f"guest allowed: {name}", send("guest", doc) == (True, ""), (send("guest", doc), hub.top_level_mutations(doc)))

# The owner-only names, for every device
for name, doc, variables in [
    ("the admin password", "query { settings { authPassword } }", {}),
    ("in a fragment", "query { settings { ...S } } fragment S on SettingsType { authUsername }", {}),
    ("set in variables", "mutation($s: PartialSettingsTypeInput!) { setSettings(input: { settings: $s }) { clientMutationId } }",
     {"s": {"authPassword": "x"}}),
    ("set in variables, escaped", None, None),
    ("a backup", "mutation { createBackup(input: {}) { url } }", {}),
    ("an uploaded extension", "mutation($f: Upload!) { installExternalExtension(input: { extensionFile: $f }) { clientMutationId } }", {}),
    ("a tracker login", "mutation { loginTrackerCredentials(input: { trackerId: 1, username: \"a\", password: \"b\" }) { isLoggedIn } }", {}),
]:
    if doc is None:  # the key escaped in JSON: decoded before the check
        body = '{"query": "mutation($s: PartialSettingsTypeInput!) { setSettings(input: { settings: $s }) { clientMutationId } }", ' \
               '"variables": {"s": {"auth\\u0050assword": "x"}}}'
        result = hub.device_may_send("full", "POST", "/api/graphql", body.encode())
    else:
        result = send("full", doc, variables)
    check(f"full access refused: {name}", result[0] is False and "owner" in result[1], result)

# Only the app's request shape
GOOD = json.dumps({"query": "{ aboutServer { name } }", "variables": {}})
for name, method, path, body in [
    ("a batch", "POST", "/api/graphql", json.dumps([{"query": "{ aboutServer { name } }"}])),
    ("a saved query by hash", "POST", "/api/graphql", json.dumps({"extensions": {"persistedQuery": {"version": 1, "sha256Hash": "ab"}}})),
    ("extensions beside a query", "POST", "/api/graphql", json.dumps({"query": "{ aboutServer { name } }", "extensions": {}})),
    ("no query", "POST", "/api/graphql", json.dumps({"variables": {}})),
    ("a query that isn't text", "POST", "/api/graphql", json.dumps({"query": ["{ settings { authPassword } }"]})),
    ("variables as text", "POST", "/api/graphql",
     json.dumps({"query": "mutation($s: PartialSettingsTypeInput!) { setSettings(input: { settings: $s }) { clientMutationId } }",
                 "variables": '{"s": {"auth\\u0050assword": "x"}}'})),  # JSON text that decodes to authPassword
    ("an operation name that isn't text", "POST", "/api/graphql", json.dumps({"query": "{ aboutServer { name } }", "operationName": 1})),
    ("a query in the address", "POST", "/api/graphql?query=%7Bsettings%7BauthPassword%7D%7D", GOOD),
    ("a query in the address of a GET", "GET", "/api/graphql?query=%7Bsettings%7BauthPassword%7D%7D", ""),
    ("not JSON", "POST", "/api/graphql", "query { aboutServer { name } }"),
    ("another address", "POST", "/api/graphql/", GOOD),
    ("REST", "POST", "/api/v1/settings", "{}"),
    ("a PUT", "PUT", "/api/graphql", GOOD),
    ("a backup download", "GET", "/api/v1/backup/export/file", ""),
    ("an install over REST", "GET", "/api/v1/extension/install/eu.kanade.x", ""),
    ("up from an icon", "GET", "/api/v1/extension/icon/..", ""),
    ("up from an icon, with a query", "GET", "/api/v1/extension/icon/..?x=1", ""),
    ("an encoded way up", "GET", "/api/v1/extension/icon/%2e%2e%2fbackup", ""),
    ("past a thumbnail", "GET", "/api/v1/manga/1/thumbnail/../../settings", ""),
]:
    for role in ("guest", "full"):
        allowed, _ = hub.device_may_send(role, method, path, body.encode())
        check(f"{role} refused: {name}", not allowed)

for path in ["/api/v1/manga/12/thumbnail", "/api/v1/manga/12/thumbnail?useCache=true",
             "/api/v1/manga/12/chapter/3/page/0", "/api/v1/manga/12/chapter/3/page/0?updatedAt=171",
             "/api/v1/extension/icon/tachiyomi-en.mangadex-v1.4.190.apk", "/api/v1/source/123456789/icon"]:
    check(f"images: {path}", all(hub.device_may_send(r, "GET", path, b"")[0] for r in ("guest", "full")))

print("\n%d failed" % len(fails) if fails else "\nall passed")
sys.exit(1 if fails else 0)
