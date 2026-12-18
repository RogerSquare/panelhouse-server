"""The GraphQL documents the Panelhouse app sends (Panelhouse/Services/Queries.swift in the app), word for word, and
variables of the right types for each. tests/test_rules.py checks the hub lets them through; tests/test_live.py
checks a real Suwayomi still accepts them. Update both lists when the app's queries change."""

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

# Variables of the right types (ids no series has, so nothing changes)
VARIABLES = {
    "Library": {"ids": [999999]},
    "Updates": {"ids": [999999], "offset": 0, "first": 10},
    "Manga": {"id": 999999},
    "SameTitle": {"pattern": "%probe%"},
    "Chapters": {"id": 999999},
    "FetchManga": {"id": 999999},
    "FetchChapters": {"id": 999999},
    "Pages": {"id": 999999},
    "SourceManga": {"source": "0", "type": "POPULAR", "page": 1, "query": None},
    "SetRead": {"ids": [999999], "read": True},
    "SetUnread": {"ids": [999999]},
    "SetProgress": {"id": 999999, "page": 0},
    "SetInLibrary": {"id": 999999, "value": False},
    "ChangeExtension": {"id": "eu.kanade.tachiyomi.extension.none"},
    "SetRepositories": {"repos": []},
}
