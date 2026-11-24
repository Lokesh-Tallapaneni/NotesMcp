# Dot-source from PowerShell:  . .\tools\env.ps1
# Pins the toolchain for this project (process scope only).

$env:JAVA_HOME = if ($env:NOTESMCP_JAVA_HOME) { $env:NOTESMCP_JAVA_HOME } else { 'C:\Program Files\Android\Android Studio\jbr' }
if (-not $env:ANDROID_HOME) { $env:ANDROID_HOME = Join-Path $env:LOCALAPPDATA 'Android\Sdk' }
$env:ANDROID_SDK_ROOT = $env:ANDROID_HOME
if (-not $env:GRADLE_USER_HOME) { $env:GRADLE_USER_HOME = 'D:\dev\gradle-home' }

$env:Path = "$env:JAVA_HOME\bin;$env:ANDROID_HOME\platform-tools;$env:Path"

if (-not (Test-Path "$env:JAVA_HOME\bin\java.exe")) { Write-Warning "env.ps1: java not found under $env:JAVA_HOME" }
if (-not (Test-Path "$env:ANDROID_HOME\platform-tools\adb.exe")) { Write-Warning "env.ps1: adb not found under $env:ANDROID_HOME\platform-tools" }
