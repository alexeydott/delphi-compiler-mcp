"""Read the installed profile and check literal lookup paths without any writes."""

import argparse
import json
from pathlib import Path


def absolute_path(value, label):
    path = Path(value)
    if not path.is_absolute():
        raise ValueError(f"{label} must be an absolute literal path")
    return path.resolve()


def inspect(profile_file, database=None, query="TStringList"):
    profile_file = absolute_path(profile_file, "profile")
    profile = json.loads(profile_file.read_text(encoding="utf-8-sig"))
    lookup = profile["components"]["lookup"]
    home = absolute_path(lookup["home"], "lookup home")
    library = absolute_path(lookup["library_database"], "library database")
    selected = absolute_path(database, "project database") if database else library
    executable, indexer = home / "delphi-lookup.exe", home / "delphi-indexer.exe"
    problems = []
    for path in (executable, indexer):
        if not path.is_file():
            problems.append({"code": "executable_missing", "path": str(path)})
    if not selected.is_file():
        problems.append({"code": "database_missing", "path": str(selected)})
    return {
        "success": not problems,
        "profile": str(profile_file),
        "lookup_home": str(home),
        "library_database": str(library),
        "database": str(selected),
        "database_role": "explicit" if database else "library",
        "database_exists": selected.is_file(),
        "problems": problems,
        "list_folders_argv": [
            str(indexer),
            "--no-config",
            "--database",
            str(selected),
            "--list-folders",
        ],
        "search_argv": [
            str(executable),
            query,
            "--no-config",
            "--database",
            str(selected),
            "-n",
            "10",
        ],
        "next_action": (
            "Inspect owning MCP status; create a missing standalone project index explicitly. "
            "Do not reconstruct paths using LOCALAPPDATA or write a hybrid-owned DB."
            if problems
            else "Use these literal argument arrays; verify results in current source."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "references/INSTALLATION.json",
    )
    parser.add_argument(
        "--database",
        type=Path,
        help="Explicit absolute project DB, never inferred from environment",
    )
    parser.add_argument("--query", default="TStringList")
    args = parser.parse_args()
    try:
        result = inspect(args.profile, args.database, args.query)
    except (OSError, ValueError, KeyError, TypeError) as error:
        result = {
            "success": False,
            "error": str(error),
            "next_action": "Read the installed skill's literal INSTALLATION.json; no environment fallback was attempted.",
        }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["success"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
