param([Parameter(Mandatory=$true)][string]$RuntimeDirectory)
# Isolated Windows Chrome profile. Uses existing owner/album entry and local emergency login; no account creation or password changes. Does not verify successful owner password entry.
$ErrorActionPreference = 'Stop'
$browser = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
$taskDir = (Join-Path $env:TEMP 'garden-owner-login-') + (Get-Date -Format 'yyyyMMdd-HHmmss')
New-Item -ItemType Directory -Path $taskDir | Out-Null
$config=Get-Content (Join-Path $RuntimeDirectory 'config\config.json') -Raw | ConvertFrom-Json
$remote=$config.remote_access.origins
$origin=$remote.meta
$publicHost=([Uri]$origin).Host
$resolver='"--host-resolver-rules=MAP '+$publicHost+' 127.0.0.1, MAP '+([Uri]$remote.immich).Host+' 127.0.0.1, MAP '+([Uri]$remote.knowledge).Host+' 127.0.0.1"'
$debugPort = 19224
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
    if ($result.exceptionDetails) { throw ('Browser evaluation failed at '+$script:phase+'; credentials withheld from output') }
    return $result.result.value
}
try {
    try { Invoke-RestMethod "http://127.0.0.1:$debugPort/json/version" -TimeoutSec 1 | Out-Null; throw 'Debug port occupied' }
    catch { if ($_.Exception.Message -eq 'Debug port occupied') { throw } }
    $process = Start-Process -FilePath $browser -ArgumentList @('--headless=new','--no-proxy-server','--no-first-run','--no-default-browser-check',$resolver,"--remote-debugging-port=$debugPort", "--user-data-dir=$taskDir\profile",'about:blank') -PassThru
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

    function Fail-Page($reason) {
        $location = Evaluate 'location.origin+location.pathname'
        $shot=Invoke-CDP 'Page.captureScreenshot' @{format='png';captureBeyondViewport=$false}
        [IO.File]::WriteAllBytes((Join-Path $taskDir 'failure.png'),[Convert]::FromBase64String($shot.data))
        $message=$reason+' at '+$location+'; evidence '+$taskDir
        [IO.File]::WriteAllText((Join-Path $taskDir 'failure.txt'),$message)
        throw $message
    }
    function Wait-Ready($expression) {
        for ($i=0; $i -lt 300; $i++) {
            Start-Sleep -Milliseconds 200
            if ((Evaluate $expression) -eq $true) { return }
            if ((Evaluate "location.pathname==='/sso/login' && document.querySelector('h1')?.textContent==='\u767b\u5f55\u6682\u672a\u5b8c\u6210'") -eq $true) {
                Fail-Page 'Unified login returned an error page; inspect the server OIDC log'
            }
        }
        Fail-Page 'Readiness timed out'
    }
    function Navigate($url,$expression) {
        Write-Output ('Checking '+$url)
        $navigation=Invoke-CDP 'Page.navigate' @{url=$url}
        if ($navigation.errorText) { Fail-Page ('Navigation failed for '+$url+': '+$navigation.errorText) }
        Wait-Ready $expression
    }
    $deep = "function nodes(root=document){return [...root.querySelectorAll('*')].flatMap(e=>[e,...(e.shadowRoot?nodes(e.shadowRoot):[])])}"
    Navigate $origin ($deep+";nodes().some(e=>e.tagName==='INPUT'&&e.type==='password')")
    $counts = Evaluate ($deep+";JSON.stringify({password:nodes().filter(e=>e.tagName==='INPUT'&&e.type==='password').length,username:nodes().filter(e=>e.tagName==='INPUT'&&e.type!=='hidden'&&e.getClientRects().length>0&&['username','uid_field','email'].includes(e.name)).length})") | ConvertFrom-Json
    if ($counts.password -ne 1 -or $counts.username -ne 0) { throw 'Owner login must only ask for the password' }
    function Login-Local {
        Navigate ($origin+'/login/local') "!!document.querySelector('#login')"
        $payload=@{password=(Get-Content (Join-Path $RuntimeDirectory 'secrets\admin-password.txt') -Raw).Trim()}|ConvertTo-Json -Compress
        $literal=$payload|ConvertTo-Json -Compress
        $ok=Evaluate "fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json','X-NAS-Request':'1'},body:$literal}).then(r=>r.ok)"
        if(-not $ok){throw 'Local test login failed'}
        Navigate $origin "!!document.querySelector('.app-row')"
    }
    Login-Local
    $owner=Evaluate "fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-NAS-Request':'1'},body:JSON.stringify({action:'app-account',app:'immich',operation:'list'})}).then(r=>r.json()).then(x=>x.accounts.find(a=>a.protected&&a.can_enter)?.id)"
    if(-not $owner){throw 'Owner entry unavailable'}
    $ownerLiteral=$owner|ConvertTo-Json -Compress
    $entry=Evaluate "fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-NAS-Request':'1'},body:JSON.stringify({action:'app-account',app:'immich',operation:'enter',id:$ownerLiteral})}).then(r=>r.json()).then(x=>x.redirect_url)"
    Invoke-CDP 'Page.navigate' @{url=$entry}|Out-Null
    Wait-Ready "location.origin==='$($remote.immich)'&&(location.pathname.startsWith('/photos')||location.pathname.startsWith('/auth/onboarding'))"
    Invoke-CDP 'Network.deleteCookies' @{name='nas_meta_session';url=$origin}|Out-Null
    Navigate $origin "!!document.querySelector('.app-row')"
    if((Evaluate "fetch('/api/status').then(r=>r.status)") -ne 200){throw 'Owner SSO reuse failed'}
    Invoke-CDP 'Network.deleteCookies' @{name='nas_meta_session';url=$origin}|Out-Null
    Navigate $origin "!!document.querySelector('.app-row')"
    if((Evaluate "fetch('/api/status').then(r=>r.status)") -ne 200){throw 'Cached owner SSO reuse failed'}
    Write-Output 'PASS: anonymous password gate and existing owner SSO reuse including cached flow'
    # Reuse an existing authorized album identity in this isolated browser only.
    $album=Evaluate "fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-NAS-Request':'1'},body:JSON.stringify({action:'app-account',app:'immich',operation:'list'})}).then(r=>r.json()).then(x=>x.accounts.find(a=>!a.protected&&['active','ready'].includes(a.state))?.id)"
    if(-not $album){throw 'No existing active album identity for regression'}
    $albumLiteral=$album|ConvertTo-Json -Compress
    $entry=Evaluate "fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-NAS-Request':'1'},body:JSON.stringify({action:'app-account',app:'immich',operation:'enter',id:$albumLiteral})}).then(r=>r.json()).then(x=>x.redirect_url)"
    if(-not $entry){throw 'Album entry unavailable'}
    Invoke-CDP 'Page.navigate' @{url=$entry}|Out-Null
    Wait-Ready "location.origin==='$($remote.immich)'&&(location.pathname.startsWith('/photos')||location.pathname.startsWith('/auth/onboarding'))"
    $before=Evaluate "fetch('/api/users/me').then(r=>r.json()).then(u=>u.id)"
    if(-not $before -or $before -eq $owner){throw 'Album identity switch failed'}
    Invoke-CDP 'Network.deleteCookies' @{name='nas_meta_session';url=$origin}|Out-Null
    Navigate $origin ($deep+";nodes().some(e=>e.tagName==='INPUT'&&e.type==='password')")
    if((Evaluate "document.body.innerText.includes('Permission denied')") -eq $true){throw 'Owner entry denied'}
    if((Evaluate "fetch('/api/status').then(r=>r.status)") -ne 401){throw 'Album identity received Meta access'}
    Write-Output 'PASS: album SSO identity reaches owner password gate and cannot access Meta'
    Login-Local
    Navigate $remote.immich "location.origin==='$($remote.immich)'&&(location.pathname.startsWith('/photos')||location.pathname.startsWith('/auth/onboarding'))"
    $after=Evaluate "fetch('/api/users/me').then(r=>r.json()).then(u=>u.id)"
    if($after -ne $before){throw 'Meta login changed the existing album application session'}
    Navigate $origin "!!document.querySelector('.app-row')"
    $logout=Evaluate "fetch('/api/logout',{method:'POST',headers:{'Content-Type':'application/json','X-NAS-Request':'1'},body:'{}'}).then(r=>r.json())"
    Invoke-CDP 'Page.navigate' @{url=$logout.logout_url}|Out-Null
    Wait-Ready ($deep+";location.pathname==='/logged-out'||nodes().some(e=>e.tagName==='INPUT'&&e.type==='password')")
    Write-Output 'PASS: local recovery leaves album application identity unchanged; test browser logged out'
}finally{
    if($socket){$socket.Dispose()}
    if($process -and -not $process.HasExited){Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue}
    Remove-Item (Join-Path $taskDir 'profile') -Recurse -Force -ErrorAction SilentlyContinue
}
