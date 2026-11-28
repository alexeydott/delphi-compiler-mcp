param(
    [string]$DelphiPath = 'D:\Embarcadero RAD Studio\23.0',
    [string]$BridgeDirectory,
    [switch]$RegisterCodex,
    [switch]$SkipPythonInstall
)
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path $PSScriptRoot -Parent
$pythonExe = Join-Path $repoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonExe)) {
    & python -m venv (Join-Path $repoRoot '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'Could not create Python environment' }
}
if (-not $SkipPythonInstall) {
    & $pythonExe -m pip install -e $repoRoot
    if ($LASTEXITCODE -ne 0) { throw 'Python package installation failed' }
}
$pluginArgs = @((Join-Path $PSScriptRoot 'install_plugin.py'), '--delphi-path', $DelphiPath)
if ($BridgeDirectory) { $pluginArgs += @('--bridge-dir', $BridgeDirectory) }
& $pythonExe @pluginArgs
if ($LASTEXITCODE -ne 0) { throw 'IDE package installation failed' }
$skillSource = Join-Path $repoRoot 'skills\delphi-compiler-mcp'
$skillDestination = Join-Path $env:USERPROFILE '.codex\skills\delphi-compiler-mcp'
New-Item -ItemType Directory -Path $skillDestination -Force | Out-Null
Copy-Item -Path (Join-Path $skillSource '*') -Destination $skillDestination -Recurse -Force
$skillReferences = Join-Path $skillDestination 'references'
New-Item -ItemType Directory -Path $skillReferences -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $repoRoot 'AGENTS.md') -Destination (Join-Path $skillReferences 'AGENTS.md') -Force
Copy-Item -LiteralPath (Join-Path $repoRoot 'README.md') -Destination (Join-Path $skillReferences 'README.md') -Force
Copy-Item -LiteralPath (Join-Path $repoRoot 'mcp_config.json') -Destination (Join-Path $skillReferences 'mcp_config.json') -Force
Copy-Item -LiteralPath (Join-Path $repoRoot 'docs') -Destination $skillReferences -Recurse -Force
if ($RegisterCodex) {
    & codex mcp add delphi-compiler-mcp --env "DELPHI_PATH=$DelphiPath" -- $pythonExe -m delphi_mcp_server.main --delphi-path $DelphiPath
    if ($LASTEXITCODE -ne 0) { throw 'Codex MCP registration failed' }
}
Write-Output "Installed. Start RAD Studio 23.0 to load the debugger package. Python: $pythonExe"
