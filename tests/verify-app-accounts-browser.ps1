param([Parameter(Mandatory=$true)][string]$RuntimeDirectory)
# Explicit live acceptance: uses ONLY the temporary account identified by private runtime/account-acceptance.json.
$ErrorActionPreference = 'Stop'
$browser = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
$taskDir = (Join-Path $RuntimeDirectory 'runtime\meta-browser-') + (Get-Date -Format 'yyyyMMdd-HHmmss')
New-Item -ItemType Directory -Path $taskDir | Out-Null
$debugPort = 19223
$process = $null
$socket = $null
$script:sequence = 0
$config=Get-Content (Join-Path $RuntimeDirectory 'config\config.json') -Raw|ConvertFrom-Json
$origin=$config.sso.origin
$immichOrigin=$config.remote_access.origins.immich
$fixture=Get-Content (Join-Path $RuntimeDirectory 'runtime\account-acceptance.json') -Raw|ConvertFrom-Json
$key=$fixture.id
$accountState=Get-Content (Join-Path $RuntimeDirectory 'state\app-accounts\immich.json') -Raw|ConvertFrom-Json
$expected=$accountState.accounts.$key.user_id
$owner=(Get-Content (Join-Path $RuntimeDirectory 'state\sso-accounts.json') -Raw|ConvertFrom-Json).immich_user_id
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
    $process = Start-Process -FilePath $browser -ArgumentList @('--headless=new','--no-proxy-server',('"--host-resolver-rules=MAP '+([Uri]$origin).Host+' 127.0.0.1, MAP '+([Uri]$immichOrigin).Host+' 127.0.0.1"'),'--no-first-run','--no-default-browser-check',"--remote-debugging-port=$debugPort", "--user-data-dir=$taskDir\profile",'about:blank') -PassThru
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
    Invoke-CDP 'Page.navigate' @{url=($origin+'/login/local')} | Out-Null
    for ($attempt=0; $attempt -lt 120; $attempt++) {
        Start-Sleep -Milliseconds 200
        if ((Evaluate "location.origin==='$origin' && document.readyState==='complete'") -eq $true) { break }
    }
    if ((Evaluate "(()=>{let inputs=[...document.querySelectorAll('#login input')].filter(input=>input.type!=='hidden');return inputs.length===1&&inputs[0].name==='password'&&inputs[0].type==='password'})()") -ne $true) { throw ('Login page unavailable: '+(Evaluate "JSON.stringify({url:location.origin+location.pathname,title:document.title,text:document.body.innerText.slice(0,160)})")) }
    if((Evaluate "fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-NAS-Request':'1'},body:JSON.stringify({action:'app-account',app:'immich',operation:'list'})}).then(r=>r.status===401)")-ne $true){throw 'Account API allowed an unauthenticated request'}
    $password = (Get-Content (Join-Path $RuntimeDirectory 'secrets\admin-password.txt') -Raw).Trim()
    $payload = @{password=$password} | ConvertTo-Json -Compress
    $literal = $payload | ConvertTo-Json -Compress
    $login = Evaluate "fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json','X-NAS-Request':'1'},body:$literal}).then(r=>r.json())"
    if (-not $login.ok) { throw 'Test browser login failed' }
    Invoke-CDP 'Page.navigate' @{url=($origin+'/')} | Out-Null
    function Wait-Ready($expression) {
        for ($i=0; $i -lt 400; $i++) { Start-Sleep -Milliseconds 150; if ((Evaluate $expression) -eq $true) { return } }
        $shot=Invoke-CDP 'Page.captureScreenshot' @{format='png'}
        [IO.File]::WriteAllBytes((Join-Path $taskDir 'failure.png'),[Convert]::FromBase64String($shot.data))
        throw ('Page readiness timed out: ' + $expression + '; evidence '+$taskDir)
    }
    function Navigate($path,$expression) { Invoke-CDP 'Page.navigate' @{url=($origin+$path)} | Out-Null; Wait-Ready $expression }

    Navigate '/apps' "!!window.viewStatus?.apps&&accountViews.has('immich')"
    Evaluate "document.querySelector('#app-immich').open=true"|Out-Null
    Wait-Ready "accountViews.get('immich').loaded"
    if((Evaluate "accountViews.get('immich').rows.some(r=>r.id==='$key'&&r.can_enter)")-ne $true){throw 'Temporary account is not available'}
    foreach($width in @(1440,390)){
      Invoke-CDP 'Emulation.setDeviceMetricsOverride' @{width=$width;height=1000;deviceScaleFactor=1;mobile=($width -eq 390)}|Out-Null
      if((Evaluate "(()=>{accountViews.get('immich').input.value='preserved draft';return document.documentElement.scrollWidth<=innerWidth+1})()")-ne $true){throw 'Account management overflow'}
      Evaluate "accountViews.get('immich').block.section.scrollIntoView({block:'start',behavior:'instant'});window.scrollBy(0,-135)"|Out-Null
      $shot=Invoke-CDP 'Page.captureScreenshot' @{format='png'}
      [IO.File]::WriteAllBytes((Join-Path $taskDir ("accounts-$width.png")),[Convert]::FromBase64String($shot.data))
    }
    if((Evaluate "refresh().then(()=>accountViews.get('immich').input.value==='preserved draft')")-ne $true){throw 'Account draft lost on refresh'}
    # Entry API starts a browser-bound handoff; only the app origin sets its own OAuth cookies.
    $entry=Evaluate "request('/api/action',{action:'app-account',app:'immich',operation:'enter',id:'$key'})"
    if($entry.entry_cookies){throw 'Entry cookies must not be exposed in JSON'}
    Invoke-CDP 'Page.navigate' @{url=$entry.redirect_url}|Out-Null
    Wait-Ready "location.origin==='$immichOrigin'&&(location.pathname.startsWith('/photos')||location.pathname==='/auth/onboarding')"
    $user=Evaluate "fetch('/api/users/me').then(r=>r.json()).then(u=>u.id)"
    if($user-ne $expected){throw 'Delegated OAuth logged into the wrong account'}
    if((Evaluate "Promise.all([fetch('/api/users/me').then(r=>r.json()),fetch('/api/admin/users').then(r=>r.status),fetch('/api/albums').then(r=>r.json())]).then(([u,status,albums])=>!u.isAdmin&&status===403&&albums.length===0)")-ne $true){throw 'Temporary identity acquired administrator or existing album access'}
    Write-Output 'PASS: temporary user authenticated through OIDC without an application password; empty library and no admin access'
    # A selected secondary identity must not obtain a management OIDC authorization code.
    $deny=$origin+'/auth/application/o/authorize/?'+[Uri]::EscapeDataString('')
    $query='client_id=garden-meta&response_type=code&scope=openid%20email%20profile&state=account-deny&redirect_uri='+[Uri]::EscapeDataString($origin+'/sso/callback')
    Invoke-CDP 'Page.navigate' @{url=($origin+'/auth/application/o/authorize/?'+$query)}|Out-Null
    Start-Sleep -Seconds 2
    if((Evaluate "location.pathname==='/sso/callback'&&location.search.includes('code=')")-eq $true){throw 'Secondary identity obtained a Meta authorization code'}
    Write-Output 'PASS: secondary identity cannot authorize the management provider'
    Navigate '/apps' "!!window.viewStatus?.apps&&accountViews.has('immich')"
    # Delete and restore must preserve original administrator and reject future login of deleted user.
    $deleted=Evaluate "request('/api/action',{action:'app-account',app:'immich',operation:'delete',id:'$key',confirmed:true})"
    if($deleted.state-ne 'deleted'){throw 'Deletion did not complete'}
    Invoke-CDP 'Page.navigate' @{url=($config.remote_access.origins.immich+'/api/users/me')}|Out-Null
    Wait-Ready "location.origin==='$immichOrigin'&&document.readyState==='complete'"
    if((Evaluate "fetch('/api/users/me').then(r=>r.status===401)")-ne $true){throw 'Old Immich session remains valid after deletion'}
    Navigate '/apps' "!!window.viewStatus?.apps"
    $refused=Evaluate "fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-NAS-Request':'1'},body:JSON.stringify({action:'app-account',app:'immich',operation:'enter',id:'$key'})}).then(r=>r.status===400)"
    if($refused-ne $true){throw 'Deleted user can still obtain an entry ticket'}
    $restored=Evaluate "request('/api/action',{action:'app-account',app:'immich',operation:'restore',id:'$key'})"
    if($restored.state-ne 'ready'){throw 'Restore did not complete'}
    # Switching away from an existing browser session must reach the original administrator.
    $entry=Evaluate "request('/api/action',{action:'app-account',app:'immich',operation:'enter',id:'$owner'})"
    Invoke-CDP 'Page.navigate' @{url=$entry.redirect_url}|Out-Null
    Wait-Ready "location.origin==='$immichOrigin'&&(location.pathname.startsWith('/photos')||location.pathname==='/auth/onboarding')"
    $user=Evaluate "fetch('/api/users/me').then(r=>r.json()).then(u=>u.id)"
    if($user-ne $owner){throw 'Switching did not restore the original account'}
    if((Evaluate "fetch('/api/auth/logout',{method:'POST'}).then(r=>r.ok)")-ne $true){throw 'Test browser session cleanup failed'}
    Navigate '/apps' "!!window.viewStatus?.apps"
    Evaluate "request('/api/logout',{})"|Out-Null
    Write-Output ('PASS: account UI, isolated identity, delete/restore and switching to protected owner; '+$taskDir)
}finally{
    if($socket){$socket.Dispose()}
    if($process -and -not $process.HasExited){Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue}
}
