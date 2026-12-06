param([Parameter(Mandatory=$true)][string]$RuntimeDirectory)
# Isolated Windows Chrome profile: real browser CORS/API reads only; no sync configuration changes.
$ErrorActionPreference = 'Stop'
$browser = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
$taskDir = (Join-Path $RuntimeDirectory 'runtime\sso-browser-') + (Get-Date -Format 'yyyyMMdd-HHmmss')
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
    $password = (Get-Content (Join-Path $RuntimeDirectory 'secrets\admin-password.txt') -Raw).Trim() | ConvertTo-Json -Compress
    Evaluate ($deep+";(()=>{let input=nodes().find(e=>e.tagName==='INPUT'&&e.type==='password');Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,$password);input.dispatchEvent(new Event('input',{bubbles:true,composed:true}));input.dispatchEvent(new Event('change',{bubbles:true,composed:true}));let submit=nodes().find(e=>e.tagName==='BUTTON'&&e.type==='submit');if(!submit)throw Error('No submit');submit.click();return true})()") | Out-Null
    Wait-Ready "['/','/apps'].includes(location.pathname) && !!document.querySelector('.app-row')"
    $meta = Evaluate "fetch('/api/status').then(r=>r.json()).then(s=>Object.keys(s.apps).length)"
    if ($meta -ne 6) { throw 'Authenticated Meta status unavailable' }
    Navigate ($origin+'/files') "location.pathname==='/files' && document.readyState==='complete' && !!document.querySelector('#file-list')"
    Write-Output 'PASS: one password; Meta and read-only files share browser identity'
    Navigate $remote.immich "location.origin==='$($remote.immich)' && (location.pathname.startsWith('/photos')||location.pathname==='/auth/onboarding')"
     $immich=Evaluate "fetch('/api/users/me').then(r=>r.json()).then(u=>u.id)"
    $accounts=Get-Content (Join-Path $RuntimeDirectory 'state\sso-accounts.json') -Raw | ConvertFrom-Json
    if ($immich -ne $accounts.immich_user_id) { throw 'SSO must preserve the existing Immich user ID' }
    Write-Output 'PASS: existing Immich account reached through OIDC without a second password'
    Navigate ($remote.knowledge+'/login') "location.origin==='$($remote.knowledge)' && document.readyState==='complete'"
    Invoke-CDP 'Page.navigate' @{url=($remote.knowledge+'/login/sso-saml')} | Out-Null
    Wait-Ready "location.origin==='$($remote.knowledge)' && document.readyState==='complete' && (document.body.innerText.includes('Dashboard') || document.body.innerText.includes('Sign out') || document.body.innerText.includes('Log out') || document.body.innerText.includes('Logout'))"
    Write-Output 'PASS: Joplin SAML browser login completed without a second password'
     $script:phase='native-code-page'
    Navigate ($remote.knowledge+'/login/sso-saml-app') "location.origin==='$($remote.knowledge)' && location.pathname==='/api/saml' && document.readyState==='complete' && /\b\d{3}-\d{3}-\d{3}\b/.test(document.body.innerText)"
    $script:phase='native-code-read'
    $code=Evaluate "document.body?.innerText.match(/\b\d{3}-\d{3}-\d{3}\b/)?.[0]?.replaceAll('-','')"
    if (-not $code) { throw 'Native authorization page lost its code' }
    $codeJson=$code | ConvertTo-Json -Compress
    $exchange=Evaluate ("fetch('/api/login_with_code/'+"+$codeJson+").then(async r=>({status:r.status,body:await r.json()}))")
    $session=$exchange.body
    if ($exchange.status -ne 200 -or -not $session.id -or -not $session.user_id) { throw 'SSO client code exchange failed' }
    $replay=Evaluate ("fetch('/api/login_with_code/'+"+$codeJson+").then(r=>r.status)")
    if ($replay -ne 400) { throw 'SSO one-time code replay was not rejected' }
    [IO.File]::WriteAllText((Join-Path $RuntimeDirectory 'secrets\joplin-sso-test-session.json'),($session|ConvertTo-Json -Compress),[Text.UTF8Encoding]::new($false))
    Write-Output 'PASS: native-client SAML code exchanged once; replay rejected'
    Navigate ($remote.knowledge+'/home') "location.pathname==='/home'"
    $shot=Invoke-CDP 'Page.captureScreenshot' @{format='png';captureBeyondViewport=$false}
    [IO.File]::WriteAllBytes((Join-Path $taskDir 'joplin-sso.png'),[Convert]::FromBase64String($shot.data))
    Navigate $origin "!!document.querySelector('.app-row')"
    $script:phase='logout'
    $logout=Evaluate "fetch('/api/logout',{method:'POST',headers:{'Content-Type':'application/json','X-NAS-Request':'1'},body:'{}'}).then(r=>r.json())"
    if ((Evaluate "fetch('/api/status').then(r=>r.status)") -ne 401) { throw 'Local session not revoked' }
    Invoke-CDP 'Page.navigate' @{url=$logout.logout_url} | Out-Null
    Wait-Ready ($deep+";location.pathname==='/logged-out'||nodes().some(e=>e.tagName==='INPUT'&&e.type==='password')")
    Navigate $origin ($deep+";nodes().some(e=>e.tagName==='INPUT'&&e.type==='password')")
    Write-Output 'PASS: logout revokes the Meta session and clears this browser identity session'
    Write-Output ('SSO browser evidence: '+$taskDir)
} finally {
    if ($socket) { $socket.Dispose() }
    if ($process -and -not $process.HasExited) { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue }
}
