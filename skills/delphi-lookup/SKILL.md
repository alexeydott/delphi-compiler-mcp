---
name: delphi-lookup
description: Find Delphi/Pascal declarations, API signatures, overload candidates and references using delphi-lookup CLI or hybrid MCP/LSP. Use before Pascal edits and when project indexes are missing, stale or hidden by Windows sandbox path redirection.
---

# Delphi code search and navigation

Use lookup before Pascal edits. Read the current source at returned locations
and compile changes with the selected Delphi. Read
[the search workflow](references/docs/LOOKUP_SEARCH.md) for commands and recovery.

## Bind the search to the project

Prefer an available MCP interface; discover its actual schemas/tool prefix:

- **delphi-compiler-mcp:** `lsp_connect(backend="hybrid", workspace=<absolute-root>, settings_file=<selected-project.delphilsp.json>)`, then `lsp_index_status`.
- **Standalone lookup MCP:** `delphi_connect(workspace=..., delphi_root=<selected-IDE>, settings_file=...)`, then `delphi_status`.

Use one interface for a project session. Wait for ready project indexes and valid
context. Hybrid owns project index creation; it needs no guessed CLI database.
Search identifiers with `lsp_search_identifiers` / `delphi_search`:
`scope="project"` for current sources, `"index"` for shared libraries, `"all"`
when both are relevant. Use a bounded limit. Search prefixes are candidates.

Resolve an overload, type or callee at the **original use site** using native
definition/hover/signature help (`lsp_*` or `delphi_navigation`). Synchronize disk
or unsaved text first with `lsp_open_document` / `delphi_open_document`.
Coordinates are zero-based UTF-16. Inspect capabilities, provenance/backend,
`approximate` and `scopeCandidate`; indexed references are lexical candidates.

## Missing database is a recoverable setup failure

Do not treat `Database file ... not found` as a failed symbol search and abandon
lookup for grep. A sandbox shell's `LOCALAPPDATA` can differ from the MCP host's
and contain `#!sandbox...`. Never rebuild a returned path from that variable,
copy another session's `mcp-<hash>` or strip a sandbox prefix.

Read the adjacent installed [installation profile](references/INSTALLATION.json)
for actual `components.lookup.home` and `library_database`. The helper
[scripts/lookup_paths.py](scripts/lookup_paths.py) checks these literal paths and
prints executable/CLI argument arrays without writes. Pass `--database` only for
an explicitly selected project DB. It reports a missing project DB without
silently substituting the library DB. A source checkout needs `--profile` first.

- For an MCP-owned index, use the MCP status/search tools and the exact paths
  returned by that process. Inspect queued/running/error states before retrying.
- For a new standalone CLI index, choose a unique writable absolute DB path
  outside every checkout. Run `lsp_index_workspace` or the indexer with explicit
  `--database`, `--no-config`, selected extensions and exported compiler context;
  check success and reuse that exact path. Read the linked workflow first.
- CLI library search must explicitly pass the profile's shared `--database`;
  managed EXEs and the DB may live in different directories. Use `stdlib` for
  RTL/VCL/FMX and `third_party` for libraries. Shared `user` roots do not identify
  the current worktree. FTS5 works without Ollama.

## Refresh, confirm and continue

After saved source/include edits, use one MCP refresh and await publication.
After project/platform/defines/IDE changes, regenerate settings/context and
reconnect; inspect `contextValid`/`requiresReconnect`. Preserve separate project
and shared-library DBs and allow one writer per DB. Never delete WAL/locks to
work around a writer or manually index into a hybrid-owned DB.

Use `rg` alongside lookup for literal text, directives, config, filenames and
verification in current sources. A parser fallback or blocked indexing can
justify scoped text investigation; report its limitation. Neither a text match
nor an indexed candidate proves semantic references or overload binding.
