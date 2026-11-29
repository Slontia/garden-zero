# Windows convenience entry; all configuration and initialization stays in the Linux setup.
param([string]$Distribution='Ubuntu',[string]$HostDirectory,[string]$DataMount,[switch]$CheckOnly,[switch]$Apply,[switch]$Deploy)
$ErrorActionPreference='Stop'
if($CheckOnly -and ($Apply -or $Deploy)){throw 'CheckOnly cannot change or deploy an instance.'}
$core=(& wsl.exe -d $Distribution --exec wslpath -u $PSScriptRoot).Trim()
if($LASTEXITCODE -ne 0){throw 'Prepare a systemd-enabled WSL distribution and Docker Engine first.'}
$arguments=@('bash',"$core/setup.sh")
if($HostDirectory){$hostPath=(& wsl.exe -d $Distribution --exec wslpath -u ([IO.Path]::GetFullPath($HostDirectory))).Trim();if($LASTEXITCODE -ne 0){throw 'Cannot resolve runtime directory.'};$arguments+=@('--host',$hostPath)}
if($DataMount){$arguments+=@('--data-mount',$DataMount)}
if($CheckOnly){$arguments+='--check'}
if($Apply){$arguments+='--apply'}
if($Deploy){$arguments+='--deploy'}
& wsl.exe -d $Distribution --exec @arguments
exit $LASTEXITCODE
