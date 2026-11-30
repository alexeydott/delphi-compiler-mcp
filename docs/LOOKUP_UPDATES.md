# Lookup and DelphiAST updates

For day-to-day identifier/API search, backend selection and missing-database
recovery in a sandbox, read [LOOKUP_SEARCH.md](LOOKUP_SEARCH.md). Use literal
profile/MCP paths; the shell and host MCP can have different `LOCALAPPDATA`.

The managed build pins [delphi-lookup](https://github.com/alexeydott/delphi-lookup) at `5aeb6f3a018a908e950c00ca1f76ed9397f1f112` and verifies its [DelphiAST](https://github.com/alexeydott/DelphiAST) submodule at `b3147bafe6013f59832575d3049224507abe7371`. Update these together after checking their parser/index contracts. The installer never substitutes an unreviewed branch tip.

## What agents can use

| Change | Practical use and limits |
|---|---|
| Selected compiler context | Hybrid uses one resolved IDE/project/platform configuration for both native navigation and background indexing. Compiler-derived defines, measured conditional switches, ordered include paths and include dependencies affect the index fingerprint. Missing/ambiguous settings are errors, including when native navigation is disabled. |
| Scope/import graphs | Fresh indexed fallback candidates distinguish local/parameter shadowing, sections, imports and available member/ancestor edges. Read `scopeCandidate` on returned locations/hover data. They remain `approximate=true`; this does not provide compiler overload binding or semantic rename. Stale or unsupported graphs fall back explicitly. |
| Physical source ranges | UTF-16 source/name ranges and include ownership survive indexing and MCP navigation. Macro-generated names can have unknown selections; never invent a physical source position from their text. |
| Parser and index repairs | Better fragment recovery, contextual identifiers, generated directive runs, typed initializers and old-style objects; bounded parser ownership and streaming/prepared writes. Missing includes remain diagnostics/full-text fallbacks instead of apparently complete declarations. |
| More Pascal input types | `lsp_index_workspace(extensions="pas,inc,dpr,dpk,lpr,pp")` passes the explicit selection to the CLI. Default remains `pas`; keep the same selection on refresh. Programs/packages have module records. Hybrid's automatic project scan still selects `.pas`; CLI extension selection does not silently expand that scan. |
| Explicit non-Delphi profiles | The vendor supports opt-in schema 2 source compiler profiles, FPC syntax/modes and verified conditional values/intrinsics. Use only measured source-compiler facts. These do not turn DelphiLSP into an FPC semantic backend or infer missing layouts/includes. |

Use `lsp_index_status.status.projects[]` to inspect `target`, `contextFingerprint`, `contextValid` and `requiresReconnect`. After source/include edits, schedule `lsp_reindex` and wait for publication. After project/settings/compiler/define changes, regenerate the IDE settings and reconnect; an old context is not repaired by forcing an index with stale settings. Detection occurs when a refresh checks the configuration, not merely when status is read.

For standalone context-bound indexing, use the installed `components.lookup.context_exporter`:

```powershell
$profileFile = '<absolute-installed-skill>\references\INSTALLATION.json'
$profile = Get-Content -LiteralPath $profileFile -Raw -Encoding UTF8 | ConvertFrom-Json
$workspace = 'C:\Work\ExampleApp'
$state = '<absolute-writable-state-directory>\ExampleApp-worktree-a-Win32'
$context = Join-Path $state 'index-context.json'
& $profile.python_executable $profile.components.lookup.context_exporter `
  --workspace $workspace --delphi-root $profile.delphi_root `
  --settings "$workspace\ExampleApp.delphilsp.json" --output $context
```

Then call `lsp_index_workspace(workspace=..., database=<external-symbols.db>, index_context=<context>, extensions="pas,dpr", force=true)`. The adapter clears inherited embedding/file-manifest overrides only in the child and disables ambient CLI configuration. The vendor validates the export and rejects stale dependencies. Regenerate the export after configuration/include changes; never copy context snapshots between projects. A context-bound DB rejects an unbound writer. Keep all exports, compiler evidence and databases outside Git.

## Build and activate the pinned executables

Run `scripts/install.ps1 -DelphiPath <selected-IDE> -UpdateLookup`. Optional `-LookupHome <existing-home>` identifies the installation whose library DB should be retained; `-LookupLibraryDatabase <absolute-delphi_symbols.db>` selects it explicitly. The installer builds all three Win64 executables with the selected compiler and explicit DelphiAST paths, copies the Python engine/context exporter/public references, verifies PE architecture and records source/parser revisions and payload SHA-256 hashes in `build-manifest.json`.

The managed directory includes the IDE identity and source revision. Existing EXEs, symbol databases and user checkouts are preserved. Subsequent installs reuse the active managed distribution and its library DB; modified/incomplete managed payloads are refused. An update failure leaves the previous active profile intact. `-Offline` requires the pinned checkout/submodules and any other needed companions already present. Restart the MCP client session after activation; it must load the new entry arguments. Existing unrelated IDE processes are left alone.

The read-only shared DB can live separately from the EXEs. The profile records `library_database`; generated client arguments use `--lookup-database`. Its precedence is explicit argument, `DELPHI_LOOKUP_DATABASE`, matching installed profile, then the adjacent legacy filename. A per-call hybrid `database` overrides this reference. Vendor CLI examples must also receive the recorded `--database` path when the library DB is separate. For this layout, use the MCP library updater described below; the unmodified vendor `Update-Index.ps1` expects an adjacent database. Project-index tools refuse both the configured shared DB and the adjacent legacy shared filename.

## Migrate and refresh a shared library database

Run `scripts/update_lookup_library.py` with the profile's Python after the updated executable tests pass. It reads the active profile and the existing database's private `local-index/sources.json`. An alternate complete source selection can be passed with `--config <absolute-json>`; do not publish it. `--inventory-only` previews selection, `--incremental` opts into hash-based refresh, and `--extensions` explicitly changes the selected input suffixes. A parser upgrade should use the default full refresh to replace fallback records and old ranges even when sources are unchanged.

The adapter shares the vendor `local-index/update.lock`, uses its source selection/duplicate policy and creates a unique private job directory. It copies the live DB through SQLite backup, runs the new indexer on the working copy, then uses vendor coverage, SQLite/FTS integrity and rollback publication. Schema/content migrations happen on that copy. The prior DB is retained in the job directory as `before-local-*.db`. Failure leaves the live DB available and preserves diagnostics. Readers that prevent Windows publication must be closed deliberately; never kill another session or delete WAL files.

`local-index/mcp-latest-update.json` points to the latest job's progress, coverage, logs and backup. No project index is merged into the shared DB. The existing private source selection is reused, without adding new project roots. Optional installer flags `-UpdateLibraryIndex -LibrarySourcesConfig <json>` run the same full-refresh operation explicitly; ordinary installation preserves the DB.

Tests use synthetic sources only: the vendor EXE smoke contract, exported-context/mixed-input/stale-include checks, scope metadata through this MCP, and a format-13-to-14 copy migration with a retained backup and failed-index preservation. See [TESTING.md](TESTING.md).
