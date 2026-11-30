param(
    [Alias('IdePath')][string]$DelphiPath,
    [string]$DelphiVersion,
    [string]$BridgeDirectory,
    [switch]$RegisterCodex,
    [switch]$NoRegisterCodex,
    [switch]$SkipPythonInstall,
    [switch]$Offline,
    [switch]$SkipStdlibIndex,
    [switch]$IndexStdlib,
    [switch]$CompilerOnly,
    [switch]$SkipIdeAutopilot,
    [switch]$NoRegisterDptProtocol,
    [string]$SourcesRoot,
    [string]$LookupHome,
    [string]$LookupLibraryDatabase,
    [switch]$UpdateLookup,
    [switch]$UpdateLibraryIndex,
    [string]$LibrarySourcesConfig,
    [string]$AutopilotExe,
    [string]$EurekaLogPath,
    [string]$RefactoringRoot,
    [string]$DptExe,
    [string]$RsmExe,
    [string]$JavaHome,
    [string]$FitNesseHome
)
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path $PSScriptRoot -Parent
if (-not $DelphiPath) {
    $choices = @()
    Get-ChildItem 'HKCU:\Software\Embarcadero\BDS' -ErrorAction SilentlyContinue | ForEach-Object {
        $ideRoot = (Get-ItemProperty -LiteralPath $_.PSPath -Name RootDir -ErrorAction SilentlyContinue).RootDir
        if ($ideRoot) { $choices += @{ version = $_.PSChildName; root = $ideRoot } }
    }
    for ($index = 0; $index -lt $choices.Count; $index++) {
        Write-Output ("{0}: BDS {1} -- {2}" -f ($index + 1), $choices[$index].version, $choices[$index].root)
    }
    $selection = Read-Host 'Which Delphi version/IDE should be used? Enter its full root path or a list number'
    $number = 0
    if ([int]::TryParse($selection, [ref]$number) -and $number -ge 1 -and $number -le $choices.Count) {
        $DelphiPath = $choices[$number - 1].root
    } else { $DelphiPath = $selection }
    if (-not $DelphiPath) { throw 'Select the Delphi version and root explicitly; no path from another machine is assumed.' }
}
$DelphiPath = (Resolve-Path -LiteralPath $DelphiPath).Path.TrimEnd('\')
if ((Split-Path $DelphiPath -Leaf) -in @('bin', 'bin64')) { $DelphiPath = Split-Path $DelphiPath -Parent }
$rsvarsPath = Join-Path $DelphiPath 'bin\rsvars.bat'
if (-not (Test-Path -LiteralPath $rsvarsPath)) { throw 'Selected IDE must contain bin\rsvars.bat (debugger package requires BDS 23.0).' }
$versionMatch = [regex]::Match((Get-Content -LiteralPath $rsvarsPath -Raw), '(?im)^@?\s*SET\s+BDSCOMMONDIR\s*=.*[\\/](\d+\.\d+)\s*$')
if (-not $versionMatch.Success) { throw 'Cannot determine the BDS version from the selected IDE metadata.' }
$actualVersion = $versionMatch.Groups[1].Value
if ($DelphiVersion -and $DelphiVersion -ne $actualVersion) { throw "Requested BDS $DelphiVersion but the selected IDE is $actualVersion" }
if (-not $CompilerOnly -and ($actualVersion -ne '23.0' -or -not (Test-Path -LiteralPath (Join-Path $DelphiPath 'bin\designide290.bpl')))) {
    throw 'Debugger package: BDS 23.0 only. For another selected Delphi use -CompilerOnly; never silently switch versions.'
}
if ($RegisterCodex -and $NoRegisterCodex) { throw 'Choose RegisterCodex or NoRegisterCodex' }
if ($IndexStdlib -and $SkipStdlibIndex) { throw 'Choose IndexStdlib or SkipStdlibIndex' }
$pythonExe = Join-Path $repoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonExe)) {
    & python -m venv (Join-Path $repoRoot '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'Could not create Python environment' }
}
if (-not $SkipPythonInstall) {
    & $pythonExe -m pip install -e $repoRoot
    if ($LASTEXITCODE -ne 0) { throw 'Python package installation failed' }
}
$selectionBytes = [Text.Encoding]::UTF8.GetBytes($DelphiPath.ToLowerInvariant())
$selectionHash = [Security.Cryptography.SHA256]::Create()
try { $profileId = ([BitConverter]::ToString($selectionHash.ComputeHash($selectionBytes))).Replace('-', '').Substring(0, 12).ToLowerInvariant() }
finally { $selectionHash.Dispose() }
$stateDirectory = Join-Path $env:LOCALAPPDATA ("delphi-compiler-mcp\installations\" + $profileId)
New-Item -ItemType Directory -Path $stateDirectory -Force | Out-Null
$dependencyFile = Join-Path $stateDirectory 'dependencies.json'
$dependencyArgs = @((Join-Path $PSScriptRoot 'setup_dependencies.py'), '--delphi-path', $DelphiPath, '--output', $dependencyFile)
if ($Offline) { $dependencyArgs += '--offline' }
if ($UpdateLookup) { $dependencyArgs += '--update-lookup' }
if ($LookupLibraryDatabase) { $dependencyArgs += @('--lookup-library-database', $LookupLibraryDatabase) }
if ($SkipStdlibIndex) { $dependencyArgs += '--no-stdlib-index' }
if ($IndexStdlib) { $dependencyArgs += '--index-stdlib' }
foreach ($entry in @(@('sources-root', $SourcesRoot), @('lookup-home', $LookupHome), @('autopilot-exe', $AutopilotExe), @('eurekalog-path', $EurekaLogPath), @('refactoring-root', $RefactoringRoot), @('dpt-exe', $DptExe), @('java-home', $JavaHome), @('fitnesse-home', $FitNesseHome))) {
    if ($entry[1]) { $dependencyArgs += @("--$($entry[0])", [string]$entry[1]) }
}
& $pythonExe @dependencyArgs
if ($LASTEXITCODE -ne 0) { throw 'Companion discovery failed; inspect its explicit path arguments' }
$dependencies = Get-Content -LiteralPath $dependencyFile -Raw | ConvertFrom-Json
if ($UpdateLookup -and $dependencies.components.lookup.status -ne 'ready') {
    throw ("Pinned lookup update failed; keeping the active installation: " + $dependencies.components.lookup.reason)
}
if ($UpdateLibraryIndex) {
    if ($dependencies.components.lookup.status -ne 'ready') { throw 'Library update requires a ready lookup installation.' }
    $libraryArgs = @((Join-Path $PSScriptRoot 'update_lookup_library.py'), '--lookup-home', $dependencies.components.lookup.home,
        '--database', $dependencies.components.lookup.library_database, '--delphi-path', $DelphiPath)
    if ($LibrarySourcesConfig) { $libraryArgs += @('--config', $LibrarySourcesConfig) }
    & $pythonExe @libraryArgs
    if ($LASTEXITCODE -ne 0) { throw 'Library index update failed; inspect its private progress report. The previous database is retained.' }
}
$dependencies | Add-Member -NotePropertyName checkout_root -NotePropertyValue $repoRoot -Force
$dependencies | Add-Member -NotePropertyName python_executable -NotePropertyValue $pythonExe -Force
$dependencies | Add-Member -NotePropertyName compiler_only -NotePropertyValue ([bool]$CompilerOnly) -Force
$dependencies | Add-Member -NotePropertyName selection -NotePropertyValue 'Explicit IDE path/version selected at installation' -Force
if ($BridgeDirectory) { $dependencies | Add-Member -NotePropertyName bridge_directory -NotePropertyValue $BridgeDirectory -Force }
[System.IO.File]::WriteAllText($dependencyFile, ($dependencies | ConvertTo-Json -Depth 12), [Text.UTF8Encoding]::new($false))
$serverArguments = @('-m', 'delphi_mcp_server.main') + @($dependencies.arguments)
if ($BridgeDirectory) { $serverArguments += @('--bridge-dir', $BridgeDirectory) }
if ($RsmExe) {
    $RsmExe = (Resolve-Path -LiteralPath $RsmExe).Path
    $serverArguments += @('--rsm-exe', $RsmExe)
    $dependencies.components.dpt | Add-Member -NotePropertyName rsm_inspector -NotePropertyValue $RsmExe -Force
    [System.IO.File]::WriteAllText($dependencyFile, ($dependencies | ConvertTo-Json -Depth 12), [Text.UTF8Encoding]::new($false))
}
$clientConfig = @{ mcpServers = @{ 'delphi-compiler-mcp' = @{ command = $pythonExe; args = $serverArguments } } }
$clientConfigFile = Join-Path $stateDirectory 'mcp_config.json'
[System.IO.File]::WriteAllText($clientConfigFile, ($clientConfig | ConvertTo-Json -Depth 8), [Text.UTF8Encoding]::new($false))
$pluginArgs = @((Join-Path $PSScriptRoot 'install_plugin.py'), '--delphi-path', $DelphiPath)
if ($BridgeDirectory) { $pluginArgs += @('--bridge-dir', $BridgeDirectory) }
if (-not $CompilerOnly) {
    & $pythonExe @pluginArgs
    if ($LASTEXITCODE -ne 0) { throw 'IDE package installation failed' }
}
$ideAutopilotReport = Join-Path $stateDirectory 'ide-autopilot.json'
if (-not $CompilerOnly -and -not $SkipIdeAutopilot) {
    if ($dependencies.components.autopilot.status -ne 'ready') {
        throw 'IDE automation requires Autopilot sources. Install the companion or explicitly use -SkipIdeAutopilot.'
    }
    & $pythonExe (Join-Path $PSScriptRoot 'install_ide_autopilot.py') --delphi-path $DelphiPath --source-root $dependencies.components.autopilot.source_root --output $ideAutopilotReport
    if ($LASTEXITCODE -ne 0) { throw 'Autopilot IDE bridge installation failed; inspect the build log or explicitly use -SkipIdeAutopilot.' }
    $ideAutopilot = Get-Content -LiteralPath $ideAutopilotReport -Raw | ConvertFrom-Json
} else {
    $ideAutopilot = @{ status = 'skipped'; reason = 'CompilerOnly or SkipIdeAutopilot selected; F9 GUI automation requires an IDE bridge.' }
}
$dependencies.components | Add-Member -NotePropertyName ide_autopilot -NotePropertyValue $ideAutopilot -Force
$dependencies | Add-Member -NotePropertyName agent_workflow -NotePropertyValue @{
    guide = (Join-Path $repoRoot 'docs\AGENT_WORKFLOW.md')
    project_preparation_script = (Join-Path $PSScriptRoot 'prepare_agent_project.py')
    lookup_library_update_script = (Join-Path $PSScriptRoot 'update_lookup_library.py')
} -Force
[System.IO.File]::WriteAllText($dependencyFile, ($dependencies | ConvertTo-Json -Depth 12), [Text.UTF8Encoding]::new($false))
$skillSource = Join-Path $repoRoot 'skills\delphi-compiler-mcp'
$skillDestination = Join-Path $env:USERPROFILE '.codex\skills\delphi-compiler-mcp'
New-Item -ItemType Directory -Path $skillDestination -Force | Out-Null
Copy-Item -Path (Join-Path $skillSource '*') -Destination $skillDestination -Recurse -Force
$skillReferences = Join-Path $skillDestination 'references'
New-Item -ItemType Directory -Path $skillReferences -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $repoRoot 'AGENTS.md') -Destination (Join-Path $skillReferences 'AGENTS.md') -Force
Copy-Item -LiteralPath (Join-Path $repoRoot 'README.md') -Destination (Join-Path $skillReferences 'README.md') -Force
Copy-Item -LiteralPath $clientConfigFile -Destination (Join-Path $skillReferences 'mcp_config.json') -Force
$documentationRoot = Join-Path $repoRoot 'docs'
$installedDocumentation = @()
foreach ($document in (Get-ChildItem -LiteralPath $documentationRoot -File -Recurse)) {
    if ($document.Name -like '*.ru.md') { continue }
    $relativeDocument = $document.FullName.Substring($documentationRoot.Length).TrimStart('\', '/')
    $installedDocument = Join-Path (Join-Path $skillReferences 'docs') $relativeDocument
    New-Item -ItemType Directory -Path (Split-Path $installedDocument -Parent) -Force | Out-Null
    Copy-Item -LiteralPath $document.FullName -Destination $installedDocument -Force
    if ($document.Extension -eq '.md') { $installedDocumentation += $installedDocument }
}
Copy-Item -LiteralPath $dependencyFile -Destination (Join-Path $skillReferences 'INSTALLATION.json') -Force
$pathMappings = [ordered]@{}
if ($dependencies.components.lookup.status -eq 'ready') { $pathMappings['D:\Embarcadero RAD Studio\23.0\tools\delphi-lookup'] = $dependencies.components.lookup.home }
if ($dependencies.components.autopilot.status -eq 'ready') { $pathMappings['D:\tools\delphi-autopilot'] = $dependencies.components.autopilot.source_root }
if ($dependencies.components.eurekalog.root) { $pathMappings['D:\tools\EurekaLog7'] = $dependencies.components.eurekalog.root }
if ($dependencies.components.refactoring_light.root) { $pathMappings['D:\tools\DelphiRefactoringLight'] = $dependencies.components.refactoring_light.root }
if ($dependencies.components.dpt.source_root) { $pathMappings['D:\tools\WDDelphiTools'] = $dependencies.components.dpt.source_root }
if ($dependencies.components.dpt.fitnesse_home) { $pathMappings['D:\tools\SlimForDelphi'] = Split-Path $dependencies.components.dpt.fitnesse_home -Parent }
$pathMappings['D:\Embarcadero RAD Studio\23.0'] = $DelphiPath
$pathMappings['D:\tools\delphi-compiler-mcp'] = $repoRoot
$referenceFiles = @((Join-Path $skillReferences 'AGENTS.md'), (Join-Path $skillReferences 'README.md')) + $installedDocumentation
foreach ($referenceFile in $referenceFiles) {
    $referenceText = [System.IO.File]::ReadAllText($referenceFile)
    foreach ($oldPath in $pathMappings.Keys) { $referenceText = $referenceText.Replace($oldPath, [string]$pathMappings[$oldPath]) }
    [System.IO.File]::WriteAllText($referenceFile, $referenceText, [Text.UTF8Encoding]::new($false))
}
if (-not $NoRegisterCodex -and (Get-Command codex -ErrorAction SilentlyContinue)) {
    & codex mcp add delphi-compiler-mcp --env "DELPHI_PATH=$DelphiPath" -- $pythonExe @serverArguments
    if ($LASTEXITCODE -ne 0) { throw 'Codex MCP registration failed' }
    $codexConfigRoot = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }
    & $pythonExe (Join-Path $PSScriptRoot 'configure_codex.py') (Join-Path $codexConfigRoot 'config.toml') --timeout 300
    if ($LASTEXITCODE -ne 0) { throw 'Could not configure the MCP recovery deadline' }
}
$activeProfile = Join-Path $env:LOCALAPPDATA 'delphi-compiler-mcp\active-installation.json'
[System.IO.File]::WriteAllText($activeProfile, ($dependencies | ConvertTo-Json -Depth 12), [Text.UTF8Encoding]::new($false))
if (-not $CompilerOnly -and -not $NoRegisterDptProtocol) {
    & (Join-Path $PSScriptRoot 'register_dpt_protocol.ps1') -PythonExe $pythonExe -Profile $dependencyFile -StateDirectory $stateDirectory
}
foreach ($component in $dependencies.components.PSObject.Properties) {
    if ($component.Value.status) { Write-Output ($component.Name + ': ' + $component.Value.status) }
}
if ($CompilerOnly) { Write-Output "Compiler/LSP configuration installed for BDS $actualVersion. Native IDE debugger package was not installed." }
else { Write-Output "Installed for BDS $actualVersion at $DelphiPath. Restart that IDE to load the package and its Win64 pause helper." }
Write-Output "Python: $pythonExe"
Write-Output "Dependency report: $dependencyFile"
Write-Output "Client-independent MCP configuration: $clientConfigFile"
