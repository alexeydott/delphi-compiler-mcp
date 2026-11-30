"""Locate companions or build pinned upstream sources in a private installation directory."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import urllib.request
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from delphi_mcp_server.eurekalog import pe_platform
from delphi_mcp_server.toolchain import Toolchain, installed_configuration, run_process

SOURCES = {
    "dpt": (
        "https://github.com/WladiD/WDDelphiTools",
        "77031d711447d9c3da7d3e8552763fa851a3448d",
    ),
    "slim": (
        "https://github.com/WladiD/SlimForDelphi",
        "12b61b1f86b9f7636fc3815c010d22204ff64387",
    ),
    "lookup": (
        "https://github.com/alexeydott/delphi-lookup",
        "5aeb6f3a018a908e950c00ca1f76ed9397f1f112",
    ),
    "lookup_ast": (
        "https://github.com/alexeydott/DelphiAST",
        "b3147bafe6013f59832575d3049224507abe7371",
    ),
    "autopilot": (
        "https://github.com/GabrielOnDelphi/Autopilot-for-Delphi",
        "9b126dfddfb8d3edfeab7770855fb3aa57da4d79",
    ),
    "refactoring_light": (
        "https://github.com/alexeydott/DelphiRefactoringLight",
        "33ce32590e96771b0c42562f403cf50910a7d40d",
    ),
}

# Keep the parser paired with the lookup revision that integrates its contract.
LOOKUP_AST_REVISION = SOURCES["lookup_ast"][1]


async def verify_lookup_parser(source, env):
    code, output = await run_process(
        [
            shutil.which("git") or "git",
            "-C",
            str(source / "DelphiAST"),
            "rev-parse",
            "HEAD",
        ],
        source,
        env,
        20,
    )
    if code or output.strip() != LOOKUP_AST_REVISION:
        raise RuntimeError(
            "Lookup DelphiAST submodule does not match the pinned revision"
        )


def deploy_lookup_support(source, output):
    """Ship the Python engine, context exporter and their public reference docs."""
    for folder, pattern in (
        ("LSP", "*.py"),
        ("LSP", "requirements-mcp.txt"),
        ("docs", "*.md"),
        ("DelphiAST", "*.md"),
    ):
        destination = output / folder
        destination.mkdir(parents=True, exist_ok=True)
        for file in (source / folder).glob(pattern):
            shutil.copy2(file, destination / file.name)
    (output / "Tools").mkdir(exist_ok=True)
    for name in (
        "write-index-context.py",
        "index-local-sources.py",
        "Update-Index.ps1",
    ):
        destination = output if name == "Update-Index.ps1" else output / "Tools"
        shutil.copy2(source / "Tools" / name, destination / name)
    for name in ("README.md", "AGENTS.md"):
        shutil.copy2(source / name, output / name)


def validate_lookup_manifest(home):
    recorded = json.loads((home / "build-manifest.json").read_text(encoding="utf-8"))
    required = {
        "delphi-lookup.exe",
        "delphi-indexer.exe",
        "delphi-lsp-server.exe",
        "sqlite3.dll",
        "vec0.dll",
        "LSP/delphi_lsp.py",
        "LSP/index_context.py",
        "LSP/scope_graph.py",
        "Tools/write-index-context.py",
    }
    if (
        recorded["source_revision"] != SOURCES["lookup"][1]
        or recorded["parser_revision"] != LOOKUP_AST_REVISION
        or not required.issubset(recorded["files"])
        or any(
            not (home / name).resolve().is_relative_to(home.resolve())
            or not (home / name).is_file()
            or hashlib.sha256((home / name).read_bytes()).hexdigest() != digest
            for name, digest in recorded["files"].items()
        )
    ):
        raise RuntimeError(
            "Managed lookup payload changed; preserving it instead of activating it"
        )
    return recorded


def first_complete(candidates, files):
    return next(
        (
            p.resolve()
            for p in candidates
            if all((p / name).is_file() for name in files)
        ),
        None,
    )


async def resolved_revision(name, managed, offline, env):
    url, revision = SOURCES[name]
    if re.fullmatch(r"[0-9a-f]{40}", revision):
        return revision
    lock = managed / "source-lock.json"
    entries = json.loads(lock.read_text(encoding="utf-8")) if lock.exists() else {}
    if offline:
        entry = entries.get(name, {})
        if (
            entry.get("url") != url
            or entry.get("ref") != revision
            or not re.fullmatch(r"[0-9a-f]{40}", entry.get("commit", ""))
        ):
            raise RuntimeError(
                f"Offline: missing resolved {name} {revision}; obtain it from {url}"
            )
        return entry["commit"]
    code, output = await run_process(
        [shutil.which("git") or "git", "ls-remote", url, "refs/heads/" + revision],
        managed,
        env,
        60,
    )
    commit = output.split()[0] if output.split() else ""
    if code or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise RuntimeError(f"Cannot resolve {name} {revision}: {output[-1000:]}")
    entries[name] = {"url": url, "ref": revision, "commit": commit}
    temporary = lock.with_name(lock.name + "." + uuid.uuid4().hex + ".tmp")
    temporary.write_text(json.dumps(entries, indent=2), encoding="utf-8")
    temporary.replace(lock)
    return commit


async def checkout(name, managed, offline, env, submodules=True):
    url, _ = SOURCES[name]
    revision = await resolved_revision(name, managed, offline, env)
    folder = managed / "sources" / (name + "-" + revision[:12])
    git = shutil.which("git")
    if not git:
        raise RuntimeError("Git is required to fetch missing companion sources")
    if (folder / ".git").is_dir():
        code, current = await run_process(
            [git, "-C", str(folder), "rev-parse", "HEAD"], managed, env, 20
        )
        if code == 0 and current.strip() == revision:
            code, _ = await run_process(
                [git, "-C", str(folder), "diff", "--quiet", "HEAD"], managed, env, 20
            )
            if code == 0:
                return folder
        raise RuntimeError(f"Managed checkout was changed; preserving it: {folder}")
    if offline:
        raise RuntimeError(f"Offline: missing {name}; obtain it from {url}")
    if folder.exists():
        raise RuntimeError(f"Preserving unexpected existing directory: {folder}")
    folder.mkdir(parents=True)
    for arguments in (
        ["init", str(folder)],
        ["-C", str(folder), "remote", "add", "origin", url],
        ["-C", str(folder), "fetch", "--depth=1", "origin", revision],
        ["-C", str(folder), "checkout", "--detach", revision],
        *(
            [["-C", str(folder), "submodule", "update", "--init", "--recursive"]]
            if submodules
            else []
        ),
    ):
        # Nested vendor submodules exceed MAX_PATH under a per-user cache.
        # Command-local configuration propagates to submodule Git children;
        # do not alter the user's global Git settings.
        code, output = await run_process(
            [git, "-c", "core.longpaths=true", *arguments], managed, env, 180
        )
        if code:
            raise RuntimeError(output[-4000:])
    return folder


async def build(
    toolchain, project, output, platform, extra_search_path=None, properties=None
):
    output.mkdir(parents=True, exist_ok=True)
    env = toolchain.environment()
    command = [
        str(toolchain.msbuild(env)),
        str(project),
        "/t:Build",
        "/nologo",
        "/v:minimal",
        "/nr:false",
        "/p:Config=Release",
        "/p:Platform=" + platform,
        "/p:BDS=" + str(toolchain.root),
    ]
    command += [
        f"/p:DCC_{kind}Output={output}" for kind in ("Exe", "Dcu", "Dcp", "Bpl")
    ]
    command += [
        "/p:" + key + "=" + str(value).replace(";", "%3B")
        for key, value in (properties or {}).items()
    ]
    if extra_search_path:
        nodes = ET.parse(project).getroot().findall(".//{*}DCC_UnitSearchPath")
        original = ";".join(node.text or "" for node in nodes)
        command.append(
            "/p:DCC_UnitSearchPath="
            + (original + ";" + str(extra_search_path)).replace(";", "%3B")
        )
    code, log = await run_process(command, project.parent, env, 300)
    # This pinned upstream uses hyphenated project files and underscored Pascal
    # program identifiers. DCC expands {$R *.res} using the latter; MSBuild
    # generates the former. Supply a generated-resource alias without editing source.
    if code and "E1026" in log and resource_alias(project):
        code, retried = await run_process(command, project.parent, env, 300)
        log += "\nGenerated Pascal program resource alias; rebuilt.\n" + retried
    (output / (project.stem + "-build.log")).write_text(log, encoding="utf-8")
    if code:
        raise RuntimeError(
            f"{project.name}: build failed; see {output / (project.stem + '-build.log')}. "
            + log[-1500:]
        )


def resource_alias(project):
    source = project.with_suffix(".dpr")
    if not source.is_file():
        return False
    text = source.read_text(encoding="utf-8-sig")
    program = re.search(r"\bprogram\s+(\w+)\s*;", text, re.I)
    generated = project.with_suffix(".res")
    if not program or not re.search(r"\{\$R\s+\*\.res\s*\}", text, re.I):
        return False
    alias = project.parent / (program[1] + ".res")
    if alias.exists() or not generated.is_file():
        return False
    shutil.copy2(generated, alias)
    return True


def dpt_loopback(source):
    """Keep vendor lint's temporary Slim server on loopback; preserve all else."""
    path = source / "Projects/DPT/Source/DPT.Lint.Task.pas"
    data = path.read_bytes()
    marker = b"// DelphiCompilerMCP: local lint transport only"
    if marker in data:
        return
    needle = b"LSlimServer.DefaultPort := LPort;"
    if data.count(needle) != 1:
        raise RuntimeError(
            "DPT lint source changed; review loopback adaptation before building"
        )
    newline = b"\r\n" if b"\r\n" in data else b"\n"
    replacement = (
        needle
        + newline
        + b"      "
        + marker
        + newline
        + b"      LSlimServer.Bindings.Clear;"
        + newline
        + b"      with LSlimServer.Bindings.Add do begin IP := '127.0.0.1'; Port := LPort; end;"
    )
    path.write_bytes(data.replace(needle, replacement))


def java_runtime(managed, offline):
    folder = managed / "java/temurin-21.0.13.1-2"
    home = folder / "jdk-21.0.13.1+2-jre"
    if (home / "bin/java.exe").is_file():
        return home
    if offline:
        raise RuntimeError(
            "Offline: Java 21 runtime is not installed; supply -JavaHome"
        )
    url = "https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.13.1%2B2/OpenJDK21U-jre_x64_windows_hotspot_21.0.13.1_2.zip"
    digest = "e15ee1e54a5a3b38027a09cedfa87bc3348d7dd3ce50866dd3d9671d7fffc6c1"
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / "runtime.zip"
    if not archive.exists():
        temporary = archive.with_suffix(".download")
        with (
            urllib.request.urlopen(url, timeout=60) as response,
            temporary.open("wb") as output,
        ):
            shutil.copyfileobj(response, output)
        if hashlib.sha256(temporary.read_bytes()).hexdigest() != digest:
            raise RuntimeError("Java runtime archive digest mismatch")
        temporary.replace(archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        raise RuntimeError("Cached Java runtime archive digest mismatch")
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(folder)
    return home


def dpt_build_adaptations(source):
    """Preserve argument boundaries/PID evidence and version metadata for CI."""
    path = source / "Projects/DPT/Source/DPT.Build.Task.pas"
    data = path.read_text(encoding="utf-8-sig")
    if "function DelphiMcpQuoteArgument" not in data:
        marker = "procedure TDptBuildTask.Parse("
        if (
            data.count(marker) != 1
            or data.count("RunArgs := RunArgs + ' ' + Arg;") != 1
        ):
            raise RuntimeError(
                "DPT Build parser changed; review the argument adaptation"
            )
        helper = r"""function DelphiMcpQuoteArgument(const Value: string): string;
var C: Char; Slashes: Integer;
begin
  Result := '"';
  Slashes := 0;
  for C in Value do
    if C = '\' then Inc(Slashes)
    else
    begin
      if C = '"' then Result := Result + StringOfChar('\', Slashes * 2 + 1) + C
      else Result := Result + StringOfChar('\', Slashes) + C;
      Slashes := 0;
    end;
  Result := Result + StringOfChar('\', Slashes * 2) + '"';
end;

function DelphiMcpRunDirectory(const ExePath: string): string;
begin
  Result := GetEnvironmentVariable('DELPHI_MCP_RUN_CWD');
  if Result = '' then Result := ExtractFilePath(ExePath);
end;

"""
        data = data.replace(marker, helper + marker)
        data = data.replace(
            "RunArgs := RunArgs + ' ' + Arg;",
            "RunArgs := RunArgs + ' ' + DelphiMcpQuoteArgument(Arg);",
        )
        data = data.replace(
            "PChar(ExtractFilePath(ExePath)), SI, PI)",
            "PChar(DelphiMcpRunDirectory(ExePath)), SI, PI)",
        )
        data = data.replace(
            "RunArgs, '');", "RunArgs, GetEnvironmentVariable('DELPHI_MCP_RUN_CWD'));"
        )
        path.write_text(data, encoding="utf-8-sig")
    data = path.read_text(encoding="utf-8-sig")
    if "SI.hStdOutput := GetStdHandle(STD_OUTPUT_HANDLE);" not in data:
        start = data.index("function TDptBuildTask.RunProcessInheritingConsole(")
        end = data.index("function TDptBuildTask.IsExeLocked(", start)
        block = data[start:end]
        needle = "SI.cb := SizeOf(SI);"
        if block.count(needle) != 1:
            raise RuntimeError(
                "DPT run startup changed; review standard-handle adaptation"
            )
        block = block.replace(
            needle,
            needle
            + "\n  SI.dwFlags := STARTF_USESTDHANDLES;\n  SI.hStdInput := GetStdHandle(STD_INPUT_HANDLE);\n  SI.hStdOutput := GetStdHandle(STD_OUTPUT_HANDLE);\n  SI.hStdError := GetStdHandle(STD_ERROR_HANDLE);",
        )
        path.write_text(data[:start] + block + data[end:], encoding="utf-8-sig")
    data = path.read_text(encoding="utf-8-sig")
    if "System.Flush(Output);" not in data:
        data = data.replace(
            "SI.hStdError := GetStdHandle(STD_ERROR_HANDLE);",
            "SI.hStdError := GetStdHandle(STD_ERROR_HANDLE);\n  System.Flush(Output);\n  System.Flush(ErrOutput);",
        )
        path.write_text(data, encoding="utf-8-sig")
    data = path.read_text(encoding="utf-8-sig")
    if "DELPHI_MCP_BDS_VERSION" not in data:
        expression = (
            "ExtractFileName(ExcludeTrailingPathDelimiter(Installation.RootDir))"
        )
        needle = "ProductVersion := " + expression + ";"
        if data.count(needle) != 1:
            raise RuntimeError("DPT build version selection changed; review adaptation")
        data = data.replace(
            needle,
            "ProductVersion := GetEnvironmentVariable('DELPHI_MCP_BDS_VERSION');\n  if ProductVersion = '' then "
            + needle,
        )
        path.write_text(data, encoding="utf-8-sig")
    if "function DelphiMcpStartDetached" not in data:
        helper = """function DelphiMcpStartDetached(const CommandLine, Directory: string): DWORD;
var SI: TStartupInfo; PI: TProcessInformation; SA: TSecurityAttributes;
  NullHandle: THandle; Cmd: string; I, J: Integer; Duplicate: Boolean;
  Handles: array[0..2] of THandle; Flags: array[0..2] of DWORD;
  Saved: array[0..2] of Boolean;
begin
  FillChar(SA, SizeOf(SA), 0); SA.nLength := SizeOf(SA); SA.bInheritHandle := True;
  NullHandle := CreateFile('NUL', GENERIC_READ or GENERIC_WRITE,
    FILE_SHARE_READ or FILE_SHARE_WRITE, @SA, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, 0);
  if NullHandle = INVALID_HANDLE_VALUE then RaiseLastOSError;
  Handles[0] := GetStdHandle(STD_INPUT_HANDLE);
  Handles[1] := GetStdHandle(STD_OUTPUT_HANDLE);
  Handles[2] := GetStdHandle(STD_ERROR_HANDLE);
  try
    for I := 0 to 2 do
    begin
      Duplicate := False;
      for J := 0 to I - 1 do if Handles[J] = Handles[I] then Duplicate := True;
      Saved[I] := not Duplicate and GetHandleInformation(Handles[I], Flags[I]);
      if Saved[I] then SetHandleInformation(Handles[I], HANDLE_FLAG_INHERIT, 0);
    end;
    try
      FillChar(SI, SizeOf(SI), 0); SI.cb := SizeOf(SI);
      SI.dwFlags := STARTF_USESTDHANDLES;
      SI.hStdInput := NullHandle; SI.hStdOutput := NullHandle; SI.hStdError := NullHandle;
      Cmd := CommandLine; UniqueString(Cmd);
      if not CreateProcess(nil, PChar(Cmd), nil, nil, True, CREATE_NO_WINDOW,
        nil, PChar(Directory), SI, PI) then RaiseLastOSError;
      try Result := PI.dwProcessId;
      finally CloseHandle(PI.hThread); CloseHandle(PI.hProcess); end;
    finally
      for I := 0 to 2 do if Saved[I] then
        SetHandleInformation(Handles[I], HANDLE_FLAG_INHERIT, Flags[I]);
    end;
  finally CloseHandle(NullHandle); end;
end;

"""
        data = data.replace(
            "procedure TDptBuildTask.Parse(", helper + "procedure TDptBuildTask.Parse("
        )
        start = data.index(
            "  if NoWait then\n", data.index("procedure TDptBuildAndRunTask.Execute;")
        )
        end = data.index("  else\n  begin", start)
        data = (
            data[:start]
            + """  if NoWait then
  begin
    Writeln('Starting ' + ExePath + ' ' + RunArgs + ' (detached)...');
    var LaunchPID := DelphiMcpStartDetached('"' + ExePath + '" ' + RunArgs, DelphiMcpRunDirectory(ExePath));
    Writeln('DELPHI_MCP_TARGET_PID=' + IntToStr(LaunchPID));
    System.ExitCode := 0;
  end
"""
            + data[end:]
        )
        path.write_text(data, encoding="utf-8-sig")
    data = path.read_text(encoding="utf-8-sig")
    start = data.index("function TDptBuildTask.RunProcessInheritingConsole(")
    end = data.index("function TDptBuildTask.IsExeLocked(", start)
    block = data[start:end]
    if "DELPHI_MCP_TARGET_PID=" not in block:
        needle = "    WaitForSingleObject(PI.hProcess, INFINITE);"
        if block.count(needle) != 1:
            raise RuntimeError("DPT waited launch changed; review PID evidence")
        block = block.replace(
            needle,
            "    Writeln('DELPHI_MCP_TARGET_PID=' + IntToStr(PI.dwProcessId));\n    System.Flush(Output);\n"
            + needle,
        )
        path.write_text(data[:start] + block + data[end:], encoding="utf-8-sig")
    path = source / "Projects/DPT/Source/DPT.Types.pas"
    data = path.read_text(encoding="utf-8-sig")
    if "CommandLineToArgvW(GetCommandLineW" not in data:
        data = data.replace(
            "  System.Classes,", "  System.Classes, Winapi.Windows, Winapi.ShellAPI,"
        )
        old = "constructor TCmdLineConsumer.Create;\nbegin\n  FCurrentParameter := 1;\nend;"
        new = """constructor TCmdLineConsumer.Create;
type TArgv = array[0..32767] of PWideChar; PArgv = ^TArgv;
var Count, I: Integer; Args: PPWideChar;
begin
  FCurrentParameter := 1;
  Args := CommandLineToArgvW(GetCommandLineW, Count);
  if Args = nil then RaiseLastOSError;
  try
    if Count > 1 then
    begin
      SetLength(FParams, Count - 1);
      for I := 1 to Count - 1 do FParams[I - 1] := PArgv(Args)^[I];
      FCurrentParameter := 0;
    end;
  finally LocalFree(HLOCAL(Args)); end;
end;"""
        if data.count(old) != 1:
            raise RuntimeError(
                "DPT command consumer changed; review Windows argument parsing"
            )
        path.write_text(data.replace(old, new), encoding="utf-8-sig")
    path = source / "Projects/DPT/Source/DPT.BuildEnvironment.Task.pas"
    data = path.read_text(encoding="utf-8-sig")
    if "DELPHI_MCP_BDS_VERSION" not in data:
        for expression in (
            "ExtractFileName(ExcludeTrailingPathDelimiter(Installation.RootDir))",
            "ExtractFileName(TargetBdsRoot)",
        ):
            data = data.replace(
                "ProductVersion := " + expression + ";",
                "ProductVersion := GetEnvironmentVariable('DELPHI_MCP_BDS_VERSION');\n  if ProductVersion = '' then ProductVersion := "
                + expression
                + ";",
            )
            data = data.replace(
                "var ProductVersion: String := " + expression + ";",
                "var ProductVersion: String := GetEnvironmentVariable('DELPHI_MCP_BDS_VERSION');\n  if ProductVersion = '' then ProductVersion := "
                + expression
                + ";",
            )
        path.write_text(data, encoding="utf-8-sig")
    if "DELPHI_MCP_REG_VIEW" not in data:
        needle = """RunReg(Format('reg export "HKEY_LOCAL_MACHINE\\%s" "%s" /y', [RegPath, RegFileHKLM]));"""
        replacement = """var ViewOption := GetEnvironmentVariable('DELPHI_MCP_REG_VIEW');
  if ViewOption <> '' then ViewOption := ' /reg:' + ViewOption;
  RunReg(Format('reg export "HKEY_LOCAL_MACHINE\\%s" "%s" /y', [RegPath, RegFileHKLM]) + ViewOption);"""
        if data.count(needle) != 1:
            raise RuntimeError(
                "DPT registry export changed; review the registry-view adaptation"
            )
        path.write_text(data.replace(needle, replacement), encoding="utf-8-sig")


async def configure_dpt(args, toolchain, managed, siblings, env):
    explicit = getattr(args, "dpt_exe", None)
    source = siblings / "WDDelphiTools"
    slim = siblings / "SlimForDelphi"
    if args.managed_only:
        source = managed / "sources" / ("dpt-" + SOURCES["dpt"][1][:12])
        slim = managed / "sources" / ("slim-" + SOURCES["slim"][1][:12])
    if explicit and not explicit.is_file():
        raise ValueError("Explicit DPT executable does not exist")
    if not explicit and not (source / "Projects/DPT/Source/DPT.dproj").is_file():
        source = await checkout("dpt", managed, args.offline, env)
    if not explicit and not (slim / "Source/Slim.Fixture.pas").is_file():
        slim = await checkout("slim", managed, args.offline, env, submodules=False)
    executable = explicit
    lint_digest = None
    if not explicit:
        dpt_loopback(source)
        dpt_build_adaptations(source)
        staged = managed / "build" / ("dpt-" + uuid.uuid4().hex)
        await build(
            toolchain,
            source / "Projects/DPT/Source/DPT.dproj",
            staged,
            "Win64",
            slim / "Source",
        )
        await build(
            toolchain, source / "Projects/RsmDesk/Source/RsmDesk.dproj", staged, "Win64"
        )
        await build(
            toolchain,
            Path(__file__).resolve().parents[1]
            / "bridges/rsm_inspector/DelphiMcpRsmInspector.dproj",
            staged,
            "Win64",
            properties={"WDDelphiToolsRoot": source},
        )
        lint_digest = hashlib.sha256((staged / "DPT.exe").read_bytes()).hexdigest()
        bundle_digest = hashlib.sha256(
            b"".join(
                (staged / name).read_bytes()
                for name in ("DPT.exe", "RsmDesk.exe", "DelphiMcpRsmInspector.exe")
            )
        ).hexdigest()
        output = (
            managed
            / "bin"
            / (
                "dpt-"
                + hashlib.sha256(str(toolchain.root).encode()).hexdigest()[:12]
                + "-"
                + bundle_digest[:12]
            )
        )
        if not output.exists():
            shutil.copytree(staged, output)
        executable = output / "DPT.exe"
        if hashlib.sha256(executable.read_bytes()).hexdigest() != lint_digest:
            raise RuntimeError(
                "Preserving changed managed DPT distribution: " + str(output)
            )
        if not staged.resolve().is_relative_to((managed / "build").resolve()):
            raise RuntimeError(
                "Refusing to clean a DPT build outside its managed directory"
            )
        shutil.rmtree(staged)
        shutil.copytree(
            source / "Projects/DPT/Lint", output / "Lint", dirs_exist_ok=True
        )
        template = source / "Examples/MinConsoleApp/Templates/ConsoleApp.TMPL.dproj"
        templates = output.parent / "Examples/MinConsoleApp/Templates"
        templates.mkdir(parents=True, exist_ok=True)
        shutil.copy2(template, templates / template.name)
    home = getattr(args, "java_home", None)
    java_error = None
    if home is None:
        try:
            home = await asyncio.to_thread(java_runtime, managed, args.offline)
        except (OSError, RuntimeError) as error:
            java_error = str(error)
    fitnesse = getattr(args, "fitnesse_home", None) or slim / "FitNesse"
    return {
        "status": "ready",
        "executable": str(executable.resolve()),
        "source_root": str(source),
        "source": SOURCES["dpt"][0],
        "java_home": str(home) if home else None,
        "java_error": java_error,
        "fitnesse_home": str(fitnesse.resolve()),
        "lint_executable_sha256": lint_digest,
        "rsm_inspector": str(executable.parent / "DelphiMcpRsmInspector.exe")
        if not explicit
        else None,
        "rsm_desk": str(executable.parent / "RsmDesk.exe") if not explicit else None,
        "adaptations": [
            "loopback_lint",
            "quoted_run_arguments",
            "run_pid",
            "export_version",
        ]
        if lint_digest
        else [],
        "lint_note": "Lint requires the loopback-adapted source build; an explicit arbitrary EXE is usable for artifact/project analysis only.",
    }


async def configure(args):
    toolchain = Toolchain(args.delphi_path)
    env = toolchain.environment()
    managed = args.managed_root.resolve()
    managed.mkdir(parents=True, exist_ok=True)
    siblings = args.sources_root.resolve()
    key = hashlib.sha256(str(toolchain.root).casefold().encode()).hexdigest()[:12]
    report = {
        "schema": 1,
        "delphi_root": str(toolchain.root),
        "ide_version": toolchain.ide_version,
        "arguments": ["--delphi-path", str(toolchain.root)],
        "components": {},
    }
    components = report["components"]
    native = toolchain.root / "bin/DelphiLSP.exe"
    components["native_lsp"] = {
        "status": "ready" if native.is_file() else "missing",
        "executable": str(native),
    }
    files = [
        "delphi-lookup.exe",
        "delphi-indexer.exe",
        "delphi-lsp-server.exe",
        "sqlite3.dll",
        "vec0.dll",
    ]
    active = installed_configuration()
    active_lookup = (
        active.get("components", {}).get("lookup", {})
        if active.get("delphi_root")
        and Path(active["delphi_root"]).resolve() == toolchain.root
        else {}
    )
    if (
        not args.lookup_home
        and not args.managed_only
        and not args.update_lookup
        and active_lookup.get("home")
    ):
        active_home = Path(active_lookup["home"])
        if (active_home / "build-manifest.json").is_file():
            validate_lookup_manifest(active_home)
    candidates = (
        [args.lookup_home]
        if args.lookup_home
        else (
            []
            if args.managed_only
            else [
                *([Path(active_lookup["home"])] if active_lookup.get("home") else []),
                toolchain.root / "tools/delphi-lookup",
                siblings / "delphi-lookup/bin",
                siblings / "delphi-lookup/Release",
            ]
        )
    )
    existing_lookup = first_complete(candidates, files)
    lookup = None if args.update_lookup else existing_lookup
    if args.lookup_home and existing_lookup is None:
        raise ValueError(
            "Explicit lookup home must contain all three EXEs, sqlite3.dll and vec0.dll"
        )
    if args.autopilot_exe and not args.autopilot_exe.is_file():
        raise ValueError("Explicit Autopilot executable does not exist")
    try:
        acquisition = "existing"
        source_revision = None
        parser_revision = None
        manifest = None
        if not lookup:
            source = await checkout("lookup", managed, args.offline, env)
            await verify_lookup_parser(source, env)
            acquisition = "managed_build"
            code, revision = await run_process(
                [shutil.which("git") or "git", "-C", str(source), "rev-parse", "HEAD"],
                managed,
                env,
                20,
            )
            if code or not re.fullmatch(r"[0-9a-f]{40}", revision.strip()):
                raise RuntimeError("Cannot identify managed lookup source revision")
            source_revision = revision.strip()
            parser_revision = LOOKUP_AST_REVISION
            lookup = managed / "bin" / ("lookup-v2-" + key + "-" + source_revision[:12])
            manifest = lookup / "build-manifest.json"
            if not manifest.is_file():
                for project in ("delphi-lookup", "delphi-indexer", "delphi-lsp-server"):
                    await build(
                        toolchain,
                        source / (project + ".dproj"),
                        lookup,
                        "Win64",
                        extra_search_path=str(source / "DelphiAST/Source")
                        + ";"
                        + str(source / "DelphiAST/Source/SimpleParser"),
                    )
                for name in ("sqlite3.dll", "vec0.dll"):
                    shutil.copy2(source / "bin" / name, lookup / name)
                deploy_lookup_support(source, lookup)
                payload = [
                    p
                    for p in lookup.rglob("*")
                    if p.is_file()
                    and p.suffix in (".exe", ".dll", ".py", ".ps1", ".md", ".txt")
                    and not p.name.endswith("-build.log")
                ]
                manifest.write_text(
                    json.dumps(
                        {
                            "source_revision": source_revision,
                            "parser_revision": parser_revision,
                            "delphi_root": str(toolchain.root),
                            "platform": "Win64",
                            "files": {
                                p.relative_to(lookup).as_posix(): hashlib.sha256(
                                    p.read_bytes()
                                ).hexdigest()
                                for p in sorted(payload)
                            },
                        },
                        indent=2,
                    ),
                    encoding="utf-8",
                )
        if (lookup / "build-manifest.json").is_file():
            manifest = lookup / "build-manifest.json"
            recorded = validate_lookup_manifest(lookup)
            source_revision = recorded["source_revision"]
            parser_revision = recorded["parser_revision"]
            if acquisition == "existing":
                acquisition = "managed_reuse"
        assert first_complete([lookup], files)
        assert all(pe_platform(lookup / name) == "Win64" for name in files[:3])
        preserved_database = (
            Path(active_lookup["library_database"])
            if active_lookup.get("library_database")
            and existing_lookup
            and existing_lookup == Path(active_lookup["home"]).resolve()
            else None
        )
        database = (
            args.lookup_library_database
            or preserved_database
            or (
                existing_lookup / "delphi_symbols.db"
                if args.update_lookup and existing_lookup
                else lookup / "delphi_symbols.db"
            )
        )
        database = database.resolve()
        components["lookup"] = {
            "status": "ready",
            "home": str(lookup),
            "library_database": str(database),
            "hybrid_available": (lookup / "LSP/delphi_lsp.py").is_file(),
            "source": SOURCES["lookup"][0],
            "acquisition": acquisition,
            "source_revision": source_revision,
            "parser_revision": parser_revision,
            "build_manifest": str(manifest) if manifest else None,
            "context_exporter": str(lookup / "Tools/write-index-context.py"),
        }
        command = [
            str(lookup / "delphi-indexer.exe"),
            str(toolchain.root / "source"),
            "--no-config",
            "--database",
            str(database),
            "--category",
            "stdlib",
        ]
        components["lookup"]["library_index_command"] = command
        components["lookup"]["library_index"] = (
            "existing_preserved" if database.is_file() else "not_created"
        )
        if not database.exists() and not args.no_stdlib_index:
            index_env = dict(env)
            for key_name in ("EMBEDDING_URL", "OLLAMA_URL", "DELPHI_LOOKUP_FILE_LIST"):
                index_env.pop(key_name, None)
            code, log = await run_process(command, lookup, index_env, 1800)
            log_path = lookup / "stdlib-index.log"
            log_path.write_text(log, encoding="utf-8")
            components["lookup"]["library_index"] = "created" if code == 0 else "failed"
            components["lookup"]["library_index_log"] = str(log_path)
        report["arguments"] += [
            "--lookup-home",
            str(lookup),
            "--lookup-database",
            str(database),
        ]
    except Exception as error:
        if args.update_lookup or (
            lookup and (lookup / "build-manifest.json").is_file()
        ):
            raise RuntimeError(
                "Lookup activation refused; preserve the previous profile: "
                + str(error)
            ) from error
        components["lookup"] = {
            "status": "unavailable",
            "reason": str(error),
            "source": SOURCES["lookup"][0],
        }
    try:
        pilot_source = (
            None
            if args.managed_only
            else first_complete(
                [siblings / "delphi-autopilot"],
                ["Source/McpServer/Autopilot.Mcp.dproj"],
            )
        )
        if not pilot_source:
            pilot_source = await checkout("autopilot", managed, args.offline, env)
        executable = (
            args.autopilot_exe
            or pilot_source / "Source/McpServer/Win32_Release/Autopilot.Mcp.exe"
        )
        if not executable.is_file():
            output = managed / "bin" / ("autopilot-" + key)
            if not (output / "Autopilot.Mcp.exe").is_file():
                await build(
                    toolchain,
                    pilot_source / "Source/McpServer/Autopilot.Mcp.dproj",
                    output,
                    "Win32",
                )
            executable = output / "Autopilot.Mcp.exe"
        assert executable.is_file()
        components["autopilot"] = {
            "status": "ready",
            "executable": str(executable.resolve()),
            "source_root": str(pilot_source),
            "bridge_source": str(pilot_source / "Source/Bridge"),
        }
        report["arguments"] += ["--autopilot-exe", str(executable.resolve())]
    except Exception as error:
        components["autopilot"] = {
            "status": "unavailable",
            "reason": str(error),
            "source": SOURCES["autopilot"][0],
        }
    reference = args.refactoring_root or (
        managed / "missing-reference"
        if args.managed_only
        else siblings / "DelphiRefactoringLight"
    )
    if not reference.is_dir():
        try:
            reference = await checkout("refactoring_light", managed, args.offline, env)
        except Exception as error:
            components["refactoring_light"] = {
                "status": "optional_missing",
                "reason": str(error),
                "source": SOURCES["refactoring_light"][0],
            }
    if reference.is_dir():
        components["refactoring_light"] = {
            "status": "reference_source",
            "root": str(reference.resolve()),
            "note": "Optional IDE expert; not required by the native LSP bridge. See its README/installer for the selected IDE.",
        }
    eureka = args.eurekalog_path or siblings / "EurekaLog7"
    if (
        toolchain.ide_version == "23.0"
        and (eureka / "Packages/Studio29/ecc32.exe").is_file()
    ):
        components["eurekalog"] = {"status": "ready", "root": str(eureka.resolve())}
        report["arguments"] += ["--eurekalog-path", str(eureka.resolve())]
    elif (eureka / "Bin64/ThreadsSnapshot.exe").is_file() or (
        eureka / "Bin64/ModuleInformer.exe"
    ).is_file():
        components["eurekalog"] = {
            "status": "tools_only",
            "root": str(eureka.resolve()),
            "note": "Diagnostics available; compiler preparation requires licensed EurekaLog.",
        }
        report["arguments"] += ["--eurekalog-path", str(eureka.resolve())]
    else:
        components["eurekalog"] = {
            "status": "optional_missing",
            "source": "https://www.eurekalog.com/downloads_delphi",
            "note": "Install the vendor licensed product for compiler instrumentation; the free Tools Pack supplies diagnostics only.",
        }
    try:
        components["dpt"] = await configure_dpt(args, toolchain, managed, siblings, env)
        report["arguments"] += ["--dpt-exe", components["dpt"]["executable"]]
    except (OSError, RuntimeError) as error:
        components["dpt"] = {
            "status": "optional_missing",
            "reason": str(error),
            "source": SOURCES["dpt"][0],
        }
    components["upstream_sources"] = {
        name: {"url": url, "revision": revision}
        for name, (url, revision) in SOURCES.items()
    }
    lock = managed / "source-lock.json"
    if lock.is_file():
        report["resolved_sources"] = {
            name: entry
            for name, entry in json.loads(lock.read_text(encoding="utf-8")).items()
            if name in SOURCES and (entry.get("url"), entry.get("ref")) == SOURCES[name]
        }
    destination = args.output or managed / ("dependencies-" + key + ".json")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "report": str(destination),
                "components": {
                    k: v.get("status")
                    for k, v in components.items()
                    if k != "upstream_sources"
                },
            }
        )
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--delphi-path", type=Path, required=True)
    parser.add_argument(
        "--sources-root", type=Path, default=Path(__file__).resolve().parents[2]
    )
    parser.add_argument(
        "--managed-root",
        type=Path,
        default=Path(os.environ["LOCALAPPDATA"]) / "delphi-compiler-mcp/dependencies",
    )
    parser.add_argument("--lookup-home", type=Path)
    parser.add_argument("--lookup-library-database", type=Path)
    parser.add_argument(
        "--update-lookup",
        action="store_true",
        help="Build and activate the pinned pair privately; preserve existing lookup files and DB",
    )
    parser.add_argument("--autopilot-exe", type=Path)
    parser.add_argument("--refactoring-root", type=Path)
    parser.add_argument("--eurekalog-path", type=Path)
    parser.add_argument("--dpt-exe", type=Path)
    parser.add_argument("--java-home", type=Path)
    parser.add_argument("--fitnesse-home", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument(
        "--managed-only",
        action="store_true",
        help="Validate bootstrap without reusing sibling installations",
    )
    parser.add_argument(
        "--index-stdlib",
        dest="no_stdlib_index",
        action="store_false",
        help="Also build the initial full RTL/library index; may take a long time",
    )
    parser.add_argument(
        "--no-stdlib-index",
        action="store_true",
        default=True,
        help="Leave the initial full RTL index explicit (default); project indexing remains available",
    )
    asyncio.run(configure(parser.parse_args()))
