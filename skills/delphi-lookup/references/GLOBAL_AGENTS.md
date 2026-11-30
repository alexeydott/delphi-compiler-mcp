## Delphi/Pascal: delphi-lookup

Before editing Pascal, use the `delphi-lookup` skill at `{{LOOKUP_SKILL}}\SKILL.md`.
It documents when to use indexed search, native navigation and `rg`, with exact
CLI/MCP examples and missing-database recovery. Verify signatures in the current
source and compile the actual project after changes.

Prefer the connected lookup MCP (`delphi_connect`, `delphi_status`,
`delphi_search`, `delphi_navigation`) or compiler MCP hybrid route (`lsp_connect`,
`lsp_index_status`, `lsp_search_identifiers`, native definition/hover/signature).
Bind the actual workspace and selected IDE settings; wait for a ready valid
project context. Search `project` for checkout identifiers and `index` for
library APIs. Resolve overloads at the original use site, with zero-based UTF-16
coordinates. Indexed/lexical fallback is approximate.

A missing DB is a path/initialization error, not an empty symbol result. The
Windows sandbox can redirect `LOCALAPPDATA` to `#!sandbox...`; never reconstruct
an MCP DB path from the shell environment or copy a hash from another session.
Use literal paths returned by MCP or the skill's `references/INSTALLATION.json`.
Run its `scripts/lookup_paths.py` for read-only path checks. Hybrid creates its
own project index. For standalone CLI work, initialize a unique external DB,
check success and use the same absolute `--database` for indexing and lookup.
The shared library DB can be separate from the EXEs: use the recorded
`components.lookup.library_database` explicitly. Do not replace a missing
project DB with that shared DB or abandon lookup after one setup error.

Refresh after saved edits; regenerate settings/context and reconnect after
configuration/branch changes. Keep one writer per DB and never delete DB/WAL or
lock files to bypass a writer. `rg` complements lookup for literal text,
filenames, directives and confirming current source. Report text-only fallback
limits when indexing is blocked. FTS5 does not require Ollama.

For overlapping DevExpress units prefer dxvcl23 and add only unique dxvcl25
units. Deduplicate exact files by SHA-256, never by class/overload names. Shared
library refresh is explicit and uses the selected installation's private source
selection and backup/publication workflow. Keep private project inventories and
reports outside Git.
