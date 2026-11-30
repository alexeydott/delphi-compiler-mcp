"""Install and validate the generated agent skill without rebuilding IDE binaries."""

import argparse
import html
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

LEGACY_GUIDES = (
    "DPT",
    "FAQ",
    "INSTALL",
    "DATA_BREAKPOINTS",
    "DEBUG_TROUBLESHOOTING",
    "DEBUG_WITHOUT_EUREKALOG",
)


def headings(text):
    counts, result = {}, set()
    for heading in re.findall(r"^#{1,6}\s+(.+?)\s*#*$", text, re.M):
        heading = html.unescape(re.sub(r"<[^>]+>", "", heading))
        slug = re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
        index = counts.get(slug, 0)
        counts[slug] = index + 1
        result.add(slug + (f"-{index}" if index else ""))
    return result


def verify_links(root, files=None):
    root = root.resolve()
    if files is None:
        stale = [
            name + "_RU.md"
            for name in LEGACY_GUIDES
            if (root / "references/docs" / (name + "_RU.md")).exists()
        ]
        if stale:
            raise ValueError("Retired generated guides remain: " + ", ".join(stale))
    markdown = (
        [root / name for name in files if name.lower().endswith(".md")]
        if files is not None
        else list(root.rglob("*.md"))
    )
    checked, errors = 0, []
    for file in markdown:
        text = file.read_text(encoding="utf-8-sig")
        # Fenced examples are data, not links in the installed guide.
        text = re.sub(r"^(`{3,}|~{3,})[^\n]*\n.*?^\1\s*$", "", text, flags=re.M | re.S)
        targets = re.findall(r"\]\((<[^>]+>|[^\s)]+)(?:\s+['\"][^\n]+?['\"])?\)", text)
        targets += re.findall(r"^\s{0,3}\[[^\]]+\]:\s*(<[^>]+>|\S+)", text, re.M)
        for target in targets:
            target = html.unescape(target.strip("<>"))
            if urlsplit(target).scheme:
                continue
            path, _, anchor = target.partition("#")
            destination = (file.parent / unquote(path)).resolve() if path else file
            checked += 1
            label = f"{file.relative_to(root)}: {target}"
            if not destination.is_relative_to(root):
                errors.append(label + " (outside the installed skill)")
            elif not destination.exists():
                errors.append(label + " (missing file)")
            elif (
                anchor
                and destination.suffix.lower() == ".md"
                and unquote(anchor)
                not in headings(destination.read_text(encoding="utf-8-sig"))
            ):
                errors.append(label + " (missing heading)")
    if errors:
        raise ValueError("Broken installed skill links:\n" + "\n".join(errors))
    return {"markdown_files": len(markdown), "local_links": checked}


def mappings(repo, profile):
    result = {
        r"D:\tools\delphi-compiler-mcp": str(repo),
        r"D:\Embarcadero RAD Studio\23.0": profile["delphi_root"],
    }
    components = profile.get("components", {})
    for component, field, old in (
        ("lookup", "home", r"D:\Embarcadero RAD Studio\23.0\tools\delphi-lookup"),
        ("autopilot", "source_root", r"D:\tools\delphi-autopilot"),
        ("eurekalog", "root", r"D:\tools\EurekaLog7"),
        ("refactoring_light", "root", r"D:\tools\DelphiRefactoringLight"),
        ("dpt", "source_root", r"D:\tools\WDDelphiTools"),
    ):
        if components.get(component, {}).get(field):
            result[old] = components[component][field]
    if components.get("dpt", {}).get("fitnesse_home"):
        result[r"D:\tools\SlimForDelphi"] = str(
            Path(components["dpt"]["fitnesse_home"]).parent
        )
    return sorted(result.items(), key=lambda item: len(item[0]), reverse=True)


def install(repo, destination, profile_file, client_config):
    repo, destination = repo.resolve(), destination.resolve()
    profile_bytes = profile_file.read_bytes()
    profile = json.loads(profile_bytes.decode("utf-8-sig"))
    if not Path(profile["delphi_root"]).is_absolute():
        raise ValueError("Profile must select an absolute Delphi root")
    payload = {}
    for source in (repo / "skills/delphi-compiler-mcp").rglob("*"):
        if source.is_file():
            payload[
                source.relative_to(repo / "skills/delphi-compiler-mcp").as_posix()
            ] = source.read_bytes()
    payload.update(
        {
            "references/INSTALLATION.json": profile_bytes,
            "references/mcp_config.json": client_config.read_bytes(),
        }
    )
    for name in ("README.md", "AGENTS.md", "LICENSE"):
        payload["references/" + name] = (repo / name).read_bytes()
    for source in (repo / "docs").rglob("*"):
        if source.is_file() and not source.name.lower().endswith(".ru.md"):
            payload[
                "references/docs/" + source.relative_to(repo / "docs").as_posix()
            ] = source.read_bytes()
    replacements = dict(mappings(repo, profile))
    pattern = re.compile("|".join(re.escape(old) for old in replacements))
    for name, data in payload.items():
        if name.lower().endswith(".md"):
            text = data.decode("utf-8-sig")
            text = pattern.sub(lambda match: replacements[match.group(0)], text)
            payload[name] = text.encode("utf-8")
    # Validate a complete private copy before touching an existing installation.
    with tempfile.TemporaryDirectory(prefix="delphi-skill-") as temp:
        staging = Path(temp)
        for name, data in payload.items():
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        report = verify_links(staging, payload)
    legacy = [
        destination / "references/docs" / (name + "_RU.md") for name in LEGACY_GUIDES
    ]
    # Reject junction/symlink escapes before any install or removal, including
    # stale files. Only these six former generated guides are retired.
    for target in [*(destination / name for name in payload), *legacy]:
        if not target.resolve().is_relative_to(destination):
            raise ValueError(f"Skill target escapes the selected destination: {target}")
    for name, data in payload.items():
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=target.parent, prefix=".skill-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        try:
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    report = verify_links(destination, payload)
    removed = []
    for target in legacy:
        if target.is_file():
            target.unlink()
            removed.append(target.relative_to(destination).as_posix())
    return {"skill": str(destination), **report, "removed_legacy": removed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-root", type=Path, default=Path(__file__).resolve().parents[1]
    )
    parser.add_argument(
        "--destination",
        type=Path,
        default=Path.home() / ".codex/skills/delphi-compiler-mcp",
    )
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--client-config", type=Path)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if args.verify_only:
        result = verify_links(args.destination)
    else:
        if not args.profile or not args.client_config:
            parser.error("Installation requires --profile and --client-config")
        result = install(
            args.repo_root, args.destination, args.profile, args.client_config
        )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
