# Find Delphi code with delphi-lookup

Use lookup before Pascal edits for declarations, APIs, overload candidates and
code exploration. Read the returned current source and compile after changes.
Use the selected project's compiler model to resolve a call at its original use
site. A text match or an indexed candidate does not bind an overload.

## Choose the search route

| Need | Preferred operation | Interpretation |
|---|---|---|
| Find a project identifier such as `CheckPending` | Hybrid identifier search, `scope="project"` | Prefix candidates from the selected project index |
| Find RTL/VCL/FMX or third-party APIs | Hybrid search, `scope="index"`; or CLI with explicit library DB | Shared-library candidates; inspect the actual source/IDE version |
| Resolve the declaration, callee, overload or type at a use site | Synchronize the document; native definition/hover/signature help | Check native availability and returned provenance |
| Find possible references | LSP references when supported | Indexed/lexical fallback is approximate and may be incomplete |
| Find literal messages, directives, build settings or filenames | `rg -n -F` / `rg --files` scoped to the checkout | Text evidence, useful alongside lookup |
| Missing database, stale results or empty search | Check paths/status/context, create or refresh the isolated index, retry lookup | An infrastructure error is not evidence that a symbol is absent |

Do not abandon lookup after one missing-DB error and claim that `grep` proved a
declaration or all references. `rg` is appropriate for reading/confirming current
source and investigating parser fallback files. If indexing cannot run because
of permissions, missing context or missing tools, report that limitation and
label any text-only investigation accordingly.

## Prefer MCP for project exploration

Use one of these existing interfaces; tool prefixes are client-dependent.
Do not connect both to the same large project just to repeat a query.

| Action | delphi-compiler-mcp | Standalone delphi-lookup MCP |
|---|---|---|
| Bind project and IDE context | `lsp_connect(backend="hybrid", workspace=..., settings_file=...)` | `delphi_connect(workspace=..., delphi_root=..., settings_file=...)` |
| Check readiness and real paths | `lsp_index_status()` | `delphi_status()` |
| Search candidate identifiers | `lsp_search_identifiers(query="CheckPending", scope="project", limit=10)` | `delphi_search(query="CheckPending", scope="project", limit=10)` |
| Read shared-library candidates | Same search with `scope="index"` | Same search with `scope="index"` |
| Synchronize disk/unsaved source | `lsp_open_document(file=..., text=...)` | `delphi_open_document(file=..., text=...)` |
| Resolve original use site | `lsp_definition`, `lsp_hover`, `lsp_signature_help`, etc. | `delphi_navigation(operation="definition"|"hover"|"signatureHelp", ...)` |
| Refresh saved sources | `lsp_reindex(force=...)` | `delphi_reindex(force=...)` |

Supply absolute paths and the `.delphilsp.json` produced by the selected IDE for
the actual platform/configuration. Wait for project publication/readiness; inspect
`projects[].database`, `contextValid`, `requiresReconnect`, errors and native
capabilities in the returned status. Hybrid creates its own isolated project
indexes. It does not require a manually guessed `mcp-<hash>` database or a second
CLI writer. In hybrid `lsp_connect`, the optional `database` is the **shared
library** reference, not a way to select its automatic project DB.

Search bounded candidates first, then navigate at the original use site using
zero-based lines and UTF-16 character offsets. Retain `provenance`/`backend`,
`approximate` and any `scopeCandidate`. New unsaved declarations can be visible
to native navigation without being persisted into the index. An empty result
while indexing is in progress is inconclusive. An empty ready result warrants
checking scope, spelling/prefix, configuration, source membership and parse errors.

After saved source/include edits, refresh once and await publication. After a
branch/configuration/compiler/path change, regenerate settings/context and
reconnect. Never run another writer against the same database. See
[LOOKUP_UPDATES.md](LOOKUP_UPDATES.md) for context export and migration.

## CLI: resolve paths before searching

An agent shell and the MCP server can have **different** `LOCALAPPDATA` values.
Windows sandbox may redirect the shell to a path containing `#!sandbox...`.
Consequently this is unreliable across processes:

```powershell
# Do not reconstruct a previously returned MCP path this way:
# --database "$env:LOCALAPPDATA\delphi-lookup\mcp-<copied-hash>\symbols.db"
```

Use the **complete literal absolute path returned by the owning MCP process**,
or the installed skill's adjacent `references/INSTALLATION.json`. That copy has
the selected `components.lookup.home` and separate `library_database` and does
not depend on the shell's `LOCALAPPDATA`. Never strip a sandbox prefix, guess
another user's home or scan other profiles. A path can also be truly unindexed.

The dedicated `delphi-lookup` skill includes `scripts/lookup_paths.py`. Run it
with the installed skill's Python/helper paths, or use another local Python 3.11+:

```powershell
python '<installed-delphi-lookup-skill>\scripts\lookup_paths.py'
```

It reads the adjacent installation profile, checks executable/database existence
and emits absolute CLI argument arrays. It never creates a DB, indexes, searches
or changes the environment. Use `--profile <literal-profile.json>` for an
explicit installation. For a project DB, supply `--database <literal-symbols.db>`;
exit code 2 / `database_missing` means initialize that project index first.
The helper never substitutes the shared DB for a missing project DB.

For library APIs, use the recorded DB explicitly even if it is not beside EXE:

```powershell
$profileFile = '<absolute-installed-skill>\references\INSTALLATION.json'
$profile = Get-Content -LiteralPath $profileFile -Raw -Encoding UTF8 | ConvertFrom-Json
$lookupHome = $profile.components.lookup.home
$libraryDb = $profile.components.lookup.library_database
if (-not (Test-Path -LiteralPath $libraryDb -PathType Leaf)) { throw 'Library DB missing; inspect installation' }
& "$lookupHome\delphi-indexer.exe" --no-config --database $libraryDb --list-folders
& "$lookupHome\delphi-lookup.exe" 'TStringList' --no-config --database $libraryDb --category stdlib -n 5
& "$lookupHome\delphi-lookup.exe" 'TcxGrid' --no-config --database $libraryDb --category third_party -n 5
```

CLI searches use FTS5 by default, not the MCP identifier-prefix search. No Ollama
is required. Avoid speculative semantic/vector flags. Categories classify source
roots; `--category user` in the shared DB does not mean the current worktree.

## Create a standalone project index when needed

Prefer hybrid for a project with valid IDE settings. Use standalone indexing when
native navigation is unavailable or a separate CLI snapshot is needed. Choose a
new writable directory **outside all source checkouts**, unique to this
project/worktree/configuration. Pass its full absolute path to every operation.
Do not copy a hash from another session. Store it in private task state.

With delphi-compiler-mcp, call:

```text
lsp_index_workspace(workspace=<absolute-root>, database=<absolute-external-symbols.db>,
                    index_context=<exported-context.json>, extensions="pas,dpr,dpk,inc")
```

Inspect `success`, `exit_code`, `output` and the exact returned `database`.
Then `lsp_connect(backend="lookup", workspace=..., database=<same-returned-path>)`
provides indexed workspace symbols/navigation. `lsp_search_identifiers` belongs
to hybrid; use `lsp_workspace_symbols` for standalone lookup. A plain default
index scans only `.pas`; retain the chosen extensions on refresh.

Equivalent CLI, with variables set to verified absolute paths:

```powershell
& "$lookupHome\delphi-indexer.exe" $workspace --no-config --database $projectDb `
  --category user --extensions pas,dpr,dpk,inc --index-context $context
if ($LASTEXITCODE -ne 0) { throw 'Indexing failed; inspect diagnostics before searching' }
if (-not (Test-Path -LiteralPath $projectDb -PathType Leaf)) { throw 'Index was not published' }
& "$lookupHome\delphi-indexer.exe" --no-config --database $projectDb --list-folders
& "$lookupHome\delphi-lookup.exe" 'CheckPending' --no-config --database $projectDb -n 10
```

Export `index_context` using the installation's context exporter and selected IDE
settings; the procedure is in [LOOKUP_UPDATES.md](LOOKUP_UPDATES.md). A no-context
CLI scan can be used for approximate lexical exploration, but it cannot certify
conditional branches, include resolution or target semantics. Do not silently
remove a required context to bypass a validation error. Never write a contextless
scan into an existing context-bound DB. Do not manually write hybrid-owned DBs.

## Recover the reported missing-DB failure

1. Treat `Database file ... not found` as a path/initialization failure, not an
   empty symbol search. Record the exact attempted path without discovery tokens.
2. Check the path with `Test-Path -LiteralPath`. Compare the shell environment
   with the literal path from MCP status/index result or the installed profile.
3. If the MCP owns the index, search through that MCP after status is ready. Do
   not recreate its path using shell environment variables or run a CLI writer.
4. If this is a new standalone project index, create it explicitly as above;
   reuse the returned DB path. Never create an empty file to silence the error.
5. For access denied, use the host MCP or the client's authorized filesystem
   access mechanism. Do not disable sandboxing or change global environment
   variables. For `database is locked`, inspect the active indexer and wait;
   never delete the DB/WAL/lock or start another writer.
6. Retry the lookup, inspect current source and state any remaining limitation.

Shared-library maintenance is a separate explicit operation with backup and
publication checks. Do not rebuild the shared DB merely to repair a missing
project DB. Keep project paths, DB inventories, reports and context exports private.
