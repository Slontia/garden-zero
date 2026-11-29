param([string]$Module='business',[string]$Distribution='Ubuntu',[string]$ConfigFile)
$ErrorActionPreference='Stop'
$linuxPath=(& wsl.exe -d $Distribution -- wslpath -u $PSScriptRoot).Trim()
if($LASTEXITCODE -ne 0){exit $LASTEXITCODE}
$config=if($ConfigFile){[IO.Path]::GetFullPath($ConfigFile)}else{Join-Path (Split-Path -Parent $PSScriptRoot) 'system\config\config.json'}
$linuxConfig=(& wsl.exe -d $Distribution -- wslpath -u $config).Trim()
if($LASTEXITCODE -ne 0){exit $LASTEXITCODE}
& wsl.exe -d $Distribution -- env "NAS_HOST_CONFIG=$linuxConfig" bash "$linuxPath/stop.sh" $Module
exit $LASTEXITCODE
