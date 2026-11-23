param([string]$Action = 'build', [string]$Library = 'music')
$projectPath = $PSScriptRoot
Push-Location -LiteralPath $projectPath
try {
    $buildArgs = @($Action)
    if ($Action -eq 'audio-tester-run') { $buildArgs += $Library }
    wsl bash scripts/build.sh @buildArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
