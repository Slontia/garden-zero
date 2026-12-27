param([Parameter(Mandatory=$true)][string]$RuntimeDirectory)
# Isolated browser layout regression; QR opening uses a local response fixture and does not alter account authorization.
$ErrorActionPreference = 'Stop'
$browser = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
$taskDir = (Join-Path $RuntimeDirectory 'runtime\meta-browser-') + (Get-Date -Format 'yyyyMMdd-HHmmss')
New-Item -ItemType Directory -Path $taskDir | Out-Null
$debugPort = 19227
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
    $process = Start-Process -FilePath $browser -ArgumentList @('--headless=new','--disable-extensions','--no-first-run','--no-default-browser-check',"--remote-debugging-port=$debugPort", "--user-data-dir=$taskDir\profile",'about:blank') -PassThru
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
    if ((Evaluate "!document.body.textContent.includes('我已阅读发布说明') && !document.querySelector('.upgrade-ack')") -ne $true) {throw 'Obsolete declaration remains'}
    if ((Evaluate "(()=>{const v=upgradeViews.get('joplin');v.load=async()=>{};v.block.section.open=true;document.querySelector('#app-joplin').open=true;setUpgrade(v,{id:'browser-fixture',state:'ready',plan:{target:'3.8.1'}});return !v.apply.disabled && v.apply.textContent==='升级'})()") -ne $true) {throw 'Ready upgrade still requires declaration'}
    if ((Evaluate "(()=>{const v=upgradeViews.get('joplin');setUpgrade(v,{id:'browser-fixture',state:'awaiting_backup_confirmation',backup:{state:'unknown',reason:'无法确认当前数据已完整备份到云端。'},backup_confirmation:'fixture'});return v.apply.getClientRects().length>0 && !v.apply.disabled && v.apply.textContent==='仍然升级' && v.status.textContent.includes('无法确认')})()") -ne $true) {throw 'Risk confirmation not visible'}
    foreach($width in @(1440,390)){
        Invoke-CDP 'Emulation.setDeviceMetricsOverride' @{width=$width;height=1000;deviceScaleFactor=1;mobile=($width -eq 390)}|Out-Null
        if ((Evaluate "(()=>{for(const card of document.querySelectorAll('.app-row'))card.open=true;return document.documentElement.scrollWidth<=innerWidth+1})()") -ne $true){throw 'Upgrade layout overflows'}
        Evaluate "document.querySelector('#app-joplin').scrollIntoView({block:'start',behavior:'instant'})"|Out-Null
        $shot=Invoke-CDP 'Page.captureScreenshot' @{format='png'}
        [IO.File]::WriteAllBytes((Join-Path $taskDir ("upgrade-$width.png")),[Convert]::FromBase64String($shot.data))
    }
    Write-Output ('PASS: no declaration, enabled ready action, conditional backup warning, desktop/mobile layout; '+$taskDir)
}finally{
    if($socket){$socket.Dispose()}
    if($process -and -not $process.HasExited){Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue}
}
