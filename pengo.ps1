param([string]$Action = 'build', [string]$Library = 'music')
$projectPath = $PSScriptRoot
Push-Location -LiteralPath $projectPath
try {
    wsl bash scripts/build.sh $Action $Library
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
