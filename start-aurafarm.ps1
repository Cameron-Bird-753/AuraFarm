<#
.SYNOPSIS
  Starts AuraFarm with your own lab. The first time it installs what is needed and asks a few questions.
.EXAMPLE
  .\start-aurafarm.ps1
.EXAMPLE
  .\start-aurafarm.ps1 -Setup      # connect more services, or change an address or a token
#>
# ASCII only: Windows PowerShell 5.1 reads a file without a byte order mark in the local code page.
[CmdletBinding()]
param(
    [switch]$Setup,
    [string]$PrivateFolder,
    [ValidateRange(0, 65535)][int]$Port = 0,
    [switch]$NoBrowser
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$ui = Join-Path $root 'ui'
$venv = Join-Path $root '.venv'
$python = Join-Path $venv 'Scripts\python.exe'
$hub = @('-m', 'aurafarm_hub')

# A message for the person instead of a PowerShell error.
function Stop-WithMessage([string]$Text) {
    Write-Host ''
    Write-Host $Text -ForegroundColor Yellow
    throw [System.OperationCanceledException]::new('stopped')
}

# Runs a program in the open terminal and stops when it fails.
function Invoke-Step([string]$Program, [string[]]$Arguments, [string]$Failed) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { Stop-WithMessage $Failed }
}

function Test-Python([string]$Program, [string[]]$Arguments) {
    if (-not (Get-Command $Program -CommandType Application -ErrorAction SilentlyContinue)) { return $false }
    # The Microsoft Store placeholder named python prints a hint and runs nothing. Errors are expected here.
    $ErrorActionPreference = 'Continue'
    try {
        $found = & $Program @Arguments -c 'import sys; print(sys.version_info >= (3, 12))' 2>$null
        return ($LASTEXITCODE -eq 0) -and ("$found" -eq 'True')
    }
    catch { return $false }
}

# The newest Python may not have all pinned packages yet, so the tested ones come first.
function Find-Python {
    foreach ($version in '-3.13', '-3.12', '-3.14') {
        if (Test-Python 'py' @($version)) { return @('py', $version) }
    }
    foreach ($name in 'python', 'python3') {
        if (Test-Python $name @()) { return @($name) }
    }
    Stop-WithMessage ("Python 3.12 or later is needed and was not found.`n" +
        "Install it from https://www.python.org/downloads/ (3.13 is a good choice), open a new terminal and run this again.")
}

function Get-Text([string]$Path) {
    if (Test-Path -LiteralPath $Path) { return [System.IO.File]::ReadAllText($Path) }
    return $null
}

function Install-Python {
    if ((Test-Path -LiteralPath $python) -and -not (Test-Python $python @())) {
        Stop-WithMessage ("The Python in $venv does not start or is older than 3.12.`n" +
            "Delete that folder and run this again: it is made anew.")
    }
    $wanted = Get-Text (Join-Path $root 'requirements.txt')
    $stamp = Join-Path $venv 'aurafarm-requirements.txt'
    if ((Test-Path -LiteralPath $python) -and ((Get-Text $stamp) -ceq $wanted)) { return }
    if (-not (Test-Path -LiteralPath $python)) {
        $found = @(Find-Python)
        Write-Host 'Making a Python environment in .venv ...'
        $arguments = @($found | Select-Object -Skip 1) + @('-m', 'venv', $venv)
        Invoke-Step $found[0] $arguments 'The Python environment could not be made. The lines above say why.'
    }
    Write-Host 'Installing the Python packages ...'
    $requirements = Join-Path $root 'requirements.txt'
    Invoke-Step $python @('-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', '-r', $requirements) `
        "The Python packages could not be installed. Check the internet connection, then run this again.`nIf it goes on, delete the folder $venv and run this again."
    [System.IO.File]::WriteAllText($stamp, $wanted)
}

function Test-UiBuild {
    $page = Join-Path $ui 'dist\index.html'
    if (-not (Test-Path -LiteralPath $page)) { return $false }
    $built = (Get-Item -LiteralPath $page).LastWriteTimeUtc
    $sources = @(Get-ChildItem -LiteralPath (Join-Path $ui 'src') -Recurse)
    foreach ($name in 'src', 'index.html', 'vite.config.ts', 'tsconfig.json', 'package.json', 'package-lock.json') {
        $sources += Get-Item -LiteralPath (Join-Path $ui $name)
    }
    return -not ($sources | Where-Object { $_.LastWriteTimeUtc -gt $built } | Select-Object -First 1)
}

function Install-Ui {
    if (Test-UiBuild) { return }
    $version = $null
    if (Get-Command 'node' -CommandType Application -ErrorAction SilentlyContinue) { $version = "$(& node --version)" }
    if (($version -notmatch '^v(\d+)\.') -or ([int]$Matches[1] -lt 24)) {
        $have = if ($version) { "found $version" } else { 'not found' }
        Stop-WithMessage ("Node.js 24 is needed to build the web pages ($have).`n" +
            "Install version 24 from https://nodejs.org/, open a new terminal and run this again.")
    }
    $modules = Join-Path $ui 'node_modules'
    $stamp = Join-Path $modules '.aurafarm-lock.json'
    $wanted = Get-Text (Join-Path $ui 'package-lock.json')
    $item = Get-Item -LiteralPath $modules -Force -ErrorAction SilentlyContinue
    # A linked folder belongs to somebody else: npm ci would empty it.
    $linked = $item -and ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint)
    Push-Location -LiteralPath $ui
    try {
        if (-not $linked -and ((Get-Text $stamp) -cne $wanted)) {
            Write-Host 'Installing the web packages ...'
            Invoke-Step 'npm.cmd' @('ci', '--no-audit', '--no-fund', '--loglevel=error') `
                'The web packages could not be installed. Check the internet connection, then run this again.'
            [System.IO.File]::WriteAllText($stamp, $wanted)
        }
        Write-Host 'Building the web pages ...'
        Invoke-Step 'npm.cmd' @('run', 'build', '--silent', '--', '--logLevel', 'warn') `
            'The web pages could not be built. The lines above say why.'
    }
    finally { Pop-Location }
}

# Only for the programs started here; put back at the end, because a script shares its terminal.
$before = @{}
foreach ($name in 'PYTHONPATH', 'AURAFARM_PORT') {
    $before[$name] = [System.Environment]::GetEnvironmentVariable($name)
}
$code = 0
try {
    Install-Python
    Install-Ui

    $env:PYTHONPATH = (Join-Path $root 'hub\src') + ';' + (Join-Path $root 'sdk\src')
    if ($Port -ne 0) { $env:AURAFARM_PORT = "$Port" }

    $arguments = $hub + 'setup'
    if (-not $Setup) { $arguments += '--if-needed' }
    if ($PrivateFolder) {
        $folder = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($PrivateFolder)
        # Windows PowerShell 5.1 would let a backslash before the closing quote swallow the quote.
        if ($folder.Length -gt 3) { $folder = $folder.TrimEnd('\') }
        $arguments += @('--private-folder', $folder)
    }
    Invoke-Step $python $arguments 'Setup did not finish. Run this again when you are ready.'
    Invoke-Step $python ($hub + @('user', 'first-admin')) 'There is no admin yet. Run this again to make one.'

    $arguments = $hub + 'start'
    if ($NoBrowser) { $arguments += '--no-browser' }
    & $python @arguments
    $code = $LASTEXITCODE
}
catch [System.OperationCanceledException] { $code = 1 }
finally {
    foreach ($name in $before.Keys) {
        [System.Environment]::SetEnvironmentVariable($name, $before[$name])
    }
}
exit $code
