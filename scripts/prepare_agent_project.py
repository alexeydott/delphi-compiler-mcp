"""Preview or persist Debug-only Autopilot settings used by IDE F9 and MSBuild.

Application startup is deliberately not rewritten: inspect its DPR and follow
docs/AGENT_WORKFLOW.md for the appropriate early StartBridge/StopBridge lifetime.
"""

import argparse
import hashlib
import json
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from delphi_mcp_server.toolchain import installed_configuration

NS = "http://schemas.microsoft.com/developer/msbuild/2003"


def prepare(project, bridge_source, config="Debug", apply=False, isolate_dcus=False):
    project = Path(project).resolve()
    bridge_source = Path(bridge_source).resolve()
    if project.suffix.lower() != ".dproj" or not project.is_file():
        raise ValueError("Select an existing .dproj")
    if config.casefold() in ("release", "base"):
        raise ValueError("Select a Debug/test configuration, never Base or Release")
    if not all((bridge_source / name).is_file() for name in (
        "Autopilot.Bridge.Vcl.pas", "Autopilot.Bridge.Fmx.pas"
    )):
        raise ValueError("Bridge source must contain the vendor VCL and FMX units")
    if any(s in str(bridge_source) for s in (";", "%", "$(", "\r", "\n")):
        raise ValueError("Bridge path contains unsupported MSBuild/search-list characters")
    original = project.read_bytes()
    root = ET.fromstring(original)
    if root.tag != "{" + NS + "}Project":
        raise ValueError("Expected an MSBuild Delphi project")
    q = lambda name: "{" + NS + "}" + name
    configs = {}
    for node in root.findall("./" + q("ItemGroup") + "/" + q("BuildConfiguration")):
        configs[node.get("Include", "")] = (
            node.findtext(q("Key")), node.findtext(q("CfgParent"))
        )
    matches = [name for name in configs if name.casefold() == config.casefold()]
    if len(matches) != 1:
        raise ValueError("Configuration must match exactly one BuildConfiguration")
    config = matches[0]
    key = configs[config][0]
    if not key or not re.fullmatch(r"Cfg_\d+", key):
        raise ValueError("Configuration needs a standard Delphi Cfg_N key")
    parents = {value[0]: value[1] for value in configs.values()}
    for name, (candidate, _) in configs.items():
        seen = set()
        while candidate in parents:
            if candidate in seen:
                raise ValueError("Cyclic configuration inheritance")
            seen.add(candidate)
            if name.casefold() == "release" and candidate == key:
                raise ValueError("Release inherits this configuration; choose an isolated test configuration")
            candidate = parents[candidate]
    frameworks = {
        n.text.casefold() for n in root.iter(q("FrameworkType")) if n.text
    }
    app_types = {n.text.casefold() for n in root.iter(q("AppType")) if n.text}
    if len(frameworks) != 1 or not frameworks <= {"vcl", "fmx"} or app_types != {"application"}:
        raise ValueError("Select a VCL or FMX application project; libraries/packages need their own host workflow")
    framework = next(iter(frameworks))
    # Preserve the project's bytes/whitespace outside our own generated group.
    bom = original.startswith(b"\xef\xbb\xbf")
    text = original.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in text else "\n"
    opening = re.search(r"<(\w+:)?Project\b", text)
    prefix = opening.group(1) or ""
    label = "DelphiMCP.Autopilot." + key
    project_id = hashlib.sha256(str(project).casefold().encode()).hexdigest()[:16]
    values = {
        "DCC_Define": "AUTOPILOT;$(DCC_Define)",
        "DCC_UnitSearchPath": str(bridge_source) + ";$(DCC_UnitSearchPath)",
        "DCC_DebugInformation": "2",
        "DCC_LocalDebugSymbols": "true",
        "DCC_DebugInfoInExe": "true",
        "DCC_RemoteDebug": "true",
        "DCC_GenerateStackFrames": "true",
        "DCC_Optimize": "false",
    }
    if isolate_dcus:
        values["DCC_DcuOutput"] = ".mcp-build\\agent\\" + project_id + r"\$(Platform)\$(Config)"
    lines = [
        "  <" + prefix + "PropertyGroup Label=" + quoteattr(label)
        + " Condition=" + quoteattr("'$(" + key + ")'!=''") + ">",
        *["    <" + prefix + k + ">" + escape(v) + "</" + prefix + k + ">"
          for k, v in values.items()],
        "  </" + prefix + "PropertyGroup>",
    ]
    block = newline.join(lines) + newline
    managed = re.compile(
        r"(?m)^[ \t]*<" + re.escape(prefix) + r"PropertyGroup\b"
        + r"(?=[^>]*\bLabel=[\"']" + re.escape(label) + r"[\"'])[^>]*>"
        + r".*?</" + re.escape(prefix) + r"PropertyGroup>[ \t]*(?:\r?\n)?",
        re.DOTALL,
    )
    old = list(managed.finditer(text))
    if len(old) > 1:
        raise ValueError("Duplicate managed property groups; inspect the project")
    if old:
        changed = text[:old[0].start()] + block + text[old[0].end():]
    else:
        imports = list(re.finditer(r"(?m)^[ \t]*<" + re.escape(prefix) + r"Import\b", text))
        if len(imports) != len(root.findall(q("Import"))):
            raise ValueError("Nested imports require manual project review")
        position = imports[0].start() if imports else text.rfind("</" + prefix + "Project>")
        if position < 0:
            raise ValueError("Project closing element not found")
        changed = text[:position] + block + text[position:]
    encoded = (b"\xef\xbb\xbf" if bom else b"") + changed.encode("utf-8")
    ET.fromstring(encoded)
    digest = hashlib.sha256(original).hexdigest()
    report = {
        "project": str(project), "config": config, "configuration_key": key,
        "framework": framework, "bridge_source": str(bridge_source),
        "changes_required": encoded != original, "applied": False,
        "original_sha256": digest, "properties": values,
        "source_review_required": True,
        "source_guide": str(Path(__file__).resolve().parents[1] / "docs/AGENT_WORKFLOW.md") + "#application-startup",
        "note": "No DPR edits. Review early bridge startup, shutdown, includes and Release behavior.",
    }
    if apply and encoded != original:
        state = Path(os.environ["LOCALAPPDATA"]) / "delphi-compiler-mcp/project-backups"
        backup = state / project_id / (digest + ".dproj.bak")
        backup.parent.mkdir(parents=True, exist_ok=True)
        if backup.exists() and backup.read_bytes() != original:
            raise ValueError("Backup collision")
        if not backup.exists():
            backup.write_bytes(original)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=project.parent, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(encoded)
            if project.read_bytes() != original:
                raise ValueError("Project changed during preparation; inspect and retry")
            os.replace(temporary, project)
        finally:
            if temporary and temporary.exists():
                temporary.unlink()
        report.update(applied=True, backup=str(backup))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--bridge-source", type=Path)
    parser.add_argument("--config", default="Debug")
    parser.add_argument("--apply", action="store_true", help="Persist the previewed configuration")
    parser.add_argument("--isolate-dcus", action="store_true")
    args = parser.parse_args()
    bridge = args.bridge_source or installed_configuration().get(
        "components", {}
    ).get("autopilot", {}).get("bridge_source")
    if not bridge:
        parser.error("Install Autopilot or provide --bridge-source")
    print(json.dumps(prepare(args.project, bridge, args.config, args.apply, args.isolate_dcus), indent=2))


if __name__ == "__main__":
    main()
