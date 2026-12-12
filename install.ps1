# Studio Background - one-line install / update for Windows (PowerShell):
#   irm https://raw.githubusercontent.com/mohamedsamy4764-netizen/studio-background/main/install.ps1 | iex
# Installs to %LOCALAPPDATA%\Programs\Studio Background (or $env:STUDIO_DIR).
# Your settings are kept on update.
$ErrorActionPreference = 'Stop'
$repo = 'mohamedsamy4764-netizen/studio-background'
$dest = if ($env:STUDIO_DIR) { $env:STUDIO_DIR } else { Join-Path $env:LOCALAPPDATA 'Programs\Studio Background' }
$tmp = Join-Path $env:TEMP ("studio-bg-" + [guid]::NewGuid())
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
try {
    Write-Host 'Studio Background: downloading...'
    $zip = Join-Path $tmp 'app.zip'
    Invoke-WebRequest -UseBasicParsing "https://github.com/$repo/archive/refs/heads/main.zip" -OutFile $zip
    Expand-Archive -Path $zip -DestinationPath (Join-Path $tmp 'x') -Force
    $src = Get-ChildItem (Join-Path $tmp 'x') -Directory | Select-Object -First 1
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    # copy the app, but never overwrite the person's settings and data
    robocopy $src.FullName $dest /E /XD data /NFL /NDL /NJH /NJS /NP | Out-Null
    New-Item -ItemType Directory -Force -Path (Join-Path $dest 'data') | Out-Null
    Write-Host 'Studio Background: setting up (first time takes a few minutes)...'
    Start-Process -FilePath (Join-Path $dest 'Setup.bat') -WorkingDirectory $dest -Wait
    Write-Host ''
    Write-Host 'Done. Open "Studio Background" from the Desktop or the Start menu.'
} finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}
