param([string]$Module='all',[string]$Distribution='Ubuntu',[string]$ConfigFile)
$ErrorActionPreference='Stop'
if(-not $ConfigFile){$locator=(& wsl.exe -d $Distribution -- wslpath -u (Join-Path $PSScriptRoot '..\lib\nas_paths.py')).Trim();$selected=(& wsl.exe -d $Distribution -- python3 -B $locator).Trim();if($LASTEXITCODE -ne 0){throw 'Select an instance in WSL first, or pass -ConfigFile'};$ConfigFile=(& wsl.exe -d $Distribution -- wslpath -w $selected).Trim();if($LASTEXITCODE -ne 0){throw 'Cannot translate instance configuration'}}
$config=if($ConfigFile){[IO.Path]::GetFullPath($ConfigFile)}else{$null}
if(Test-Path -LiteralPath $config){
 & (Join-Path $PSScriptRoot '..\tools\host\attach-native-storage.ps1') -ConfigFile $config -Distribution $Distribution
}
$linuxPath=(& wsl.exe -d $Distribution -- wslpath -u $PSScriptRoot).Trim()
if($LASTEXITCODE -ne 0){exit $LASTEXITCODE}
$linuxConfig=(& wsl.exe -d $Distribution -- wslpath -u $config).Trim()
if($LASTEXITCODE -ne 0){exit $LASTEXITCODE}
& wsl.exe -d $Distribution -- env "NAS_HOST_CONFIG=$linuxConfig" bash "$linuxPath/../lib/start.sh" $Module
exit $LASTEXITCODE
