# WOL Manager — HTML/WebView-Variante: Debug-APK bauen
# Aufruf:  .\build_html.ps1            (nur APK)
#          .\build_html.ps1 -Tests     (erst Unit-Tests, dann APK)
param(
    [switch]$Tests
)

$ErrorActionPreference = 'Stop'
# Das JDK-Verzeichnis wechselt mit jedem Update (jdk-21.0.8 -> jdk-21.0.13.1),
# also nicht hart pinnen: ein gesetztes JAVA_HOME wird übernommen, sonst gewinnt
# das neueste JDK 21 unter C:\Program Files\Android\openjdk.
$jdkFound = @(Get-ChildItem 'C:\Program Files\Android\openjdk' -Directory -Filter 'jdk-21*' -ErrorAction SilentlyContinue |
    Sort-Object Name -Descending | Select-Object -First 1 -ExpandProperty FullName)
$jdkCandidates = @($env:JAVA_HOME) + $jdkFound
$env:JAVA_HOME = $jdkCandidates |
    Where-Object { $_ -and (Test-Path (Join-Path $_ 'bin\java.exe')) } |
    Select-Object -First 1
if (-not $env:JAVA_HOME) {
    throw 'Kein JDK 21 gefunden (JAVA_HOME setzen oder unter C:\Program Files\Android\openjdk installieren).'
}
$gradle = 'C:\tools\gradle-8.7\bin\gradle.bat'
$proj = Join-Path $PSScriptRoot 'android_html'
$distDir = Join-Path $PSScriptRoot 'dist_onefile'

# Version-Sync: wol_app/__init__.py ist die Single Source of Truth —
# versionName und WebApp-Fallbacks vor jedem Build angleichen.
$py = Join-Path $PSScriptRoot 'venv\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }
& $py (Join-Path $PSScriptRoot 'update_docs_version.py')
if ($LASTEXITCODE -ne 0) { throw 'Version-Sync fehlgeschlagen' }

# Build-Nummer (Git-Commit-Zähler) — identisch mit Windows/macOS/Ubuntu/iOS bei
# gleichem Commit; kommt als versionCode in die APK und in den Dateinamen.
$buildOut = & $py (Join-Path $PSScriptRoot 'write_build_info.py') '--print' '--allow-no-git'
if ($LASTEXITCODE -ne 0) { throw 'Build-Nummer nicht ermittelbar' }
$appBuild = [int](($buildOut | Where-Object { $_ -match '^\d+$' } | Select-Object -Last 1))
Write-Host "Build-Nummer: $appBuild" -ForegroundColor Cyan

Push-Location $proj
try {
    if ($Tests) {
        Write-Host '== Unit-Tests ==' -ForegroundColor Cyan
        & $gradle :app:testDebugUnitTest --no-daemon --console=plain
        if ($LASTEXITCODE -ne 0) { throw 'Unit-Tests fehlgeschlagen' }
    }
    Write-Host '== APK-Build ==' -ForegroundColor Cyan
    & $gradle :app:assembleDebug "-PwolBuild=$appBuild" --no-daemon --console=plain 2>&1 |
        Select-String -Pattern '^e:|BUILD|FAILED|warning:' | ForEach-Object { $_.Line }
    if ($LASTEXITCODE -ne 0) { throw 'APK-Build fehlgeschlagen' }

    $apk = Join-Path $proj 'app\build\outputs\apk\debug\app-debug.apk'
    if (-not (Test-Path $apk)) { throw "APK nicht gefunden: $apk" }
    New-Item -ItemType Directory -Force $distDir | Out-Null
    # Versionsname aus build.gradle.kts lesen, damit der Dateiname immer stimmt
    $gradleFile = Join-Path $proj 'app\build.gradle.kts'
    $ver = (Select-String -Path $gradleFile -Pattern 'versionName\s*=\s*"([0-9.]+)"').Matches[0].Groups[1].Value
    $verTag = if ($appBuild -gt 0) { "$ver-$appBuild" } else { $ver }
    Get-ChildItem $distDir -Filter 'wolmanager-android-html-*-debug.apk' | Remove-Item -Force
    $out = Join-Path $distDir "wolmanager-android-html-$verTag-debug.apk"
    Copy-Item $apk $out -Force
    Get-Item $out | Select-Object Name, Length, LastWriteTime
    Write-Host "OK: $out" -ForegroundColor Green
}
finally {
    Pop-Location
}
