# dsxt-shell.ps1 - a PowerShell window with the dsxt commands (Start menu: "dsxt PowerShell"; installed by dsxt-setup)
$bin = Split-Path -Parent $MyInvocation.MyCommand.Path
$env:Path = "$bin;" + $env:Path
Set-Location $HOME
$host.UI.RawUI.WindowTitle = "dsxt"
Write-Host "dsxt (dsx-translator)" -ForegroundColor Cyan
& "$bin\dsxt.cmd" --version
Write-Host ""
Write-Host "  dsxt session                    the bridge in a window, where DSX-BSW runs (Start > dsxt > dsxt session)"
Write-Host "  dsxt bridge                     the same bridge in this console instead (Ctrl+C ends it)"
Write-Host "  dsxt bridge status              is it running, which version, DSX-BSW reachable"
Write-Host "  dsxt instrument status --line   the microscope now (read only)"
Write-Host "  dsxt format                     the study format"
Write-Host "  dsxt run FILE / study-status ID / confirm ID yes|no / cancel ID"
Write-Host "  dsxt --help                     every command"
Write-Host ""
Write-Host "Guides: $bin\..\docs   Examples: $bin\..\examples   Connect from another computer: $bin\..\connect.txt"
Write-Host "Your profile: $HOME\dsxt   Results: $HOME\dsxt_runs"
Write-Host ""
