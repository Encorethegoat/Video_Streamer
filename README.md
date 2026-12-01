1. Paste this in Vs code opening ur folder in vs code obv
"winget install --id Gyan.FFmpeg"
2. paste this :
 "$env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User") + ";$env:LOCALAPPDATA\Microsoft\WinGet\Links"
ffmpeg -version"
