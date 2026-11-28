param(
    [Parameter(Mandatory=$true)][string]$PythonExe,
    [Parameter(Mandatory=$true)][string]$Profile,
    [Parameter(Mandatory=$true)][string]$StateDirectory
)
$ErrorActionPreference = 'Stop'
$PythonExe = (Resolve-Path -LiteralPath $PythonExe).Path
$Profile = (Resolve-Path -LiteralPath $Profile).Path
$windowless = Join-Path (Split-Path $PythonExe -Parent) 'pythonw.exe'
if (Test-Path -LiteralPath $windowless) { $PythonExe = $windowless }
$command = '"' + $PythonExe + '" -m delphi_mcp_server.protocol --profile "' + $Profile + '" -- "%1"'
$root = 'HKCU:\Software\Classes\dpt'
$commandKey = Join-Path $root 'shell\open\command'
$existing = if (Test-Path -LiteralPath $commandKey) { (Get-Item -LiteralPath $commandKey).GetValue('') } else { $null }
if ($existing -and $existing -ne $command) {
    New-Item -ItemType Directory -Path $StateDirectory -Force | Out-Null
    $backup = Join-Path $StateDirectory ('dpt-protocol-before-' + [guid]::NewGuid().ToString('N') + '.reg')
    & reg.exe export 'HKCU\Software\Classes\dpt' $backup /y | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not back up the existing per-user dpt protocol' }
    Write-Output "Previous dpt protocol registration: $backup"
}
New-Item -Path $commandKey -Force | Out-Null
Set-Item -LiteralPath $root -Value 'URL:DPT Delphi source protocol'
New-ItemProperty -LiteralPath $root -Name 'URL Protocol' -Value '' -PropertyType String -Force | Out-Null
Set-Item -LiteralPath $commandKey -Value $command
Write-Output 'Registered dpt://openunit for the selected Delphi profile (HKCU).'
