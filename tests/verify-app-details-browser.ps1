param([Parameter(Mandatory=$true)][string]$RuntimeDirectory)
# Isolated browser layout regression; QR opening uses a local response fixture and does not alter account authorization.
$ErrorActionPreference = 'Stop'
$browser = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
$taskDir = (Join-Path $RuntimeDirectory 'runtime\meta-browser-') + (Get-Date -Format 'yyyyMMdd-HHmmss')
New-Item -ItemType Directory -Path $taskDir | Out-Null
$debugPort = 19223
$process = $null
$socket = $null
$script:sequence = 0
function Invoke-CDP($method, $parameters) {
    $script:sequence++
    $id = $script:sequence
    $bytes = [Text.Encoding]::UTF8.GetBytes((@{id=$id; method=$method; params=$parameters} | ConvertTo-Json -Depth 20 -Compress))
    $socket.SendAsync([ArraySegment[byte]]::new($bytes), [Net.WebSockets.WebSocketMessageType]::Text, $true, [Threading.CancellationToken]::None).GetAwaiter().GetResult() | Out-Null
    do {
        $stream = [IO.MemoryStream]::new()
        do {
            $buffer = New-Object byte[] 65536
            $received = $socket.ReceiveAsync([ArraySegment[byte]]::new($buffer), [Threading.CancellationToken]::None).GetAwaiter().GetResult()
            $stream.Write($buffer, 0, $received.Count)
        } while (-not $received.EndOfMessage)
        $message = [Text.Encoding]::UTF8.GetString($stream.ToArray()) | ConvertFrom-Json
        $stream.Dispose()
    } while ($message.id -ne $id)
    if ($message.error) { throw ('Browser protocol refused ' + $method) }
    return $message.result
}
function Evaluate($expression) {
    $result = Invoke-CDP 'Runtime.evaluate' @{expression=$expression; awaitPromise=$true; returnByValue=$true; userGesture=$true}
    if ($result.exceptionDetails) { throw 'Browser evaluation failed; credentials withheld from output' }
    return $result.result.value
}
try {
    try { Invoke-RestMethod "http://127.0.0.1:$debugPort/json/version" -TimeoutSec 1 | Out-Null; throw 'Debug port occupied' }
    catch { if ($_.Exception.Message -eq 'Debug port occupied') { throw } }
    $process = Start-Process -FilePath $browser -ArgumentList @('--headless=new','--no-first-run','--no-default-browser-check',"--remote-debugging-port=$debugPort", "--user-data-dir=$taskDir\profile",'about:blank') -PassThru
    $pages = $null
    for ($attempt=0; $attempt -lt 30; $attempt++) {
        try { $pages = Invoke-RestMethod "http://127.0.0.1:$debugPort/json/list" -TimeoutSec 2; break } catch { Start-Sleep -Milliseconds 300 }
    }
    if (-not $pages) { throw 'Isolated browser did not start' }
    $page = $pages | Where-Object { $_.type -eq 'page' } | Select-Object -First 1
    $socket = [Net.WebSockets.ClientWebSocket]::new()
    $socket.ConnectAsync([Uri]$page.webSocketDebuggerUrl, [Threading.CancellationToken]::None).GetAwaiter().GetResult() | Out-Null
    Invoke-CDP 'Page.enable' @{} | Out-Null
    Invoke-CDP 'Emulation.setDeviceMetricsOverride' @{width=1440;height=1000;deviceScaleFactor=1;mobile=$false} | Out-Null
    Invoke-CDP 'Page.navigate' @{url='http://127.0.0.1:8080/login/local'} | Out-Null
    for ($attempt=0; $attempt -lt 120; $attempt++) {
        Start-Sleep -Milliseconds 200
        if ((Evaluate "location.origin==='http://127.0.0.1:8080' && document.readyState==='complete'") -eq $true) { break }
    }
    if ((Evaluate "(()=>{let inputs=[...document.querySelectorAll('#login input')].filter(input=>input.type!=='hidden');return inputs.length===1&&inputs[0].name==='password'&&inputs[0].type==='password'})()") -ne $true) { throw 'Single-user login must only display the password field' }
    $password = (Get-Content (Join-Path $RuntimeDirectory 'secrets\admin-password.txt') -Raw).Trim()
    $payload = @{password=$password} | ConvertTo-Json -Compress
    $literal = $payload | ConvertTo-Json -Compress
    $login = Evaluate "fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json','X-NAS-Request':'1'},body:$literal}).then(r=>r.json())"
    if (-not $login.ok) { throw 'Test browser login failed' }
    Invoke-CDP 'Page.navigate' @{url='http://127.0.0.1:8080/'} | Out-Null
    function Wait-Ready($expression) {
        for ($i=0; $i -lt 120; $i++) { Start-Sleep -Milliseconds 150; if ((Evaluate $expression) -eq $true) { return } }
        throw ('Page readiness timed out: ' + $expression + ' message: ' + (Evaluate "document.querySelector('#message')?.textContent"))
    }
    function Navigate($path,$expression) { Invoke-CDP 'Page.navigate' @{url=('http://127.0.0.1:8080'+$path)} | Out-Null; Wait-Ready $expression }
    Navigate '/apps' "!!window.viewStatus?.apps&&!!document.querySelector('#git-key-form')"
    if ((Evaluate "(()=>{for(const card of document.querySelectorAll('.app-row'))card.open=true;return [...document.querySelectorAll('.app-expanded')].every(body=>!!body.querySelector('.app-detail-section .detail-list'))&&getComputedStyle(document.querySelector('#app-git')).display==='block'})()") -ne $true){throw 'Application detail structure is inconsistent'}
    if ((Evaluate "(async()=>{document.querySelector('#git-public-key').value='fixture draft';await refresh();return document.querySelector('#git-public-key').value==='fixture draft'&&document.querySelector('#app-git').open})()") -ne $true){throw 'Git key draft or expanded state lost on refresh'}
    if ((Evaluate "fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-NAS-Request':'1'},body:JSON.stringify({action:'git-key-add',key:'not a public key'})}).then(r=>r.status===400)") -ne $true){throw 'Invalid public key was not rejected'}
    if ((Evaluate "(async()=>{const original=request;let calls=0;request=async()=>{calls++;return {}};document.querySelector('#git-public-key').value='PRIVATE KEY fixture (no key material)';await submitGitKey();request=original;document.querySelector('#git-public-key').value='';return calls===0})()") -ne $true){throw 'Private keys must be rejected before browser transmission'}
    foreach($width in @(1440,390)){
        Invoke-CDP 'Emulation.setDeviceMetricsOverride' @{width=$width;height=1000;deviceScaleFactor=1;mobile=($width -eq 390)}|Out-Null
        if ((Evaluate "(()=>{for(const card of document.querySelectorAll('.app-row'))card.open=true;return document.documentElement.scrollWidth<=innerWidth+1})()") -ne $true){throw 'Expanded applications overflow on mobile/desktop'}
        foreach($app in @('immich','shared','joplin','git','files')){
            Evaluate "document.querySelector('#app-$app').scrollIntoView({block:'start',behavior:'instant'})"|Out-Null
            $shot=Invoke-CDP 'Page.captureScreenshot' @{format='png'}
            [IO.File]::WriteAllBytes((Join-Path $taskDir ("app-$app-$width.png")),[Convert]::FromBase64String($shot.data))
        }
    }
    Write-Output ('PASS: unified expanded details, preserved Git draft, invalid-key API rejection and desktop/mobile layouts; '+$taskDir)
}finally{
    if($socket){$socket.Dispose()}
    if($process -and -not $process.HasExited){Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue}
}
