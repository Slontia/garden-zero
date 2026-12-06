param([Parameter(Mandatory=$true)][string]$RuntimeDirectory,[Parameter(Mandatory=$true)][string]$Fixture)
# Isolated browser layout regression; QR opening uses a local response fixture and does not alter account authorization.
$ErrorActionPreference = 'Stop'
$browser = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
$taskDir = (Join-Path $RuntimeDirectory 'runtime\meta-browser-') + (Get-Date -Format 'yyyyMMdd-HHmmss')
New-Item -ItemType Directory -Path $taskDir | Out-Null
$debugPort = 19224
$fixtureConfig=Get-Content $Fixture -Raw|ConvertFrom-Json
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
 try {Invoke-RestMethod "http://127.0.0.1:$debugPort/json/version" -TimeoutSec 1|Out-Null;throw 'Debug port occupied'}catch{if($_.Exception.Message-eq 'Debug port occupied'){throw}}
 $process=Start-Process -FilePath $browser -ArgumentList @('--headless=new','--no-proxy-server','--host-resolver-rules="MAP *.entry.test 127.0.0.1"',('--ignore-certificate-errors-spki-list='+$fixtureConfig.spki),'--no-first-run',"--remote-debugging-port=$debugPort","--user-data-dir=$taskDir\profile",'about:blank') -PassThru
 for($i=0;$i-lt 30;$i++){try{$pages=Invoke-RestMethod "http://127.0.0.1:$debugPort/json/list" -TimeoutSec 2;break}catch{Start-Sleep -Milliseconds 200}}
 $page=$pages|Where-Object {$_.type-eq 'page'}|Select-Object -First 1
 $socket=[Net.WebSockets.ClientWebSocket]::new();$socket.ConnectAsync([Uri]$page.webSocketDebuggerUrl,[Threading.CancellationToken]::None).GetAwaiter().GetResult()|Out-Null
 Invoke-CDP 'Page.enable' @{}|Out-Null
 function Go($url){Invoke-CDP 'Page.navigate' @{url=$url}|Out-Null;for($i=0;$i-lt 100;$i++){Start-Sleep -Milliseconds 100;if((Evaluate 'document.readyState==="complete"')-eq $true){return}};throw 'Fixture page timed out'}
 Go ($fixtureConfig.app+'/fixture/old')
 Go ($fixtureConfig.meta+'/fixture/login')
 $appNames=Evaluate ("fetch('/fixture/cookie-names').then(r=>r.json()).then(d=>d.names)")
 if($appNames-contains 'fixture_access'){throw 'Application cookie leaked to management subdomain'}
 $entry=Evaluate "fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-NAS-Request':'1'},body:JSON.stringify({action:'app-account',operation:'enter',app:'fixture',id:'fixture'})}).then(r=>r.json())"
 Invoke-CDP 'Page.navigate' @{url=$entry.redirect_url}|Out-Null
 for($i=0;$i-lt 200;$i++){Start-Sleep -Milliseconds 100;if((Evaluate "location.hostname==='photos.entry.test'&&location.pathname==='/photos'&&document.readyState==='complete'")-eq $true){break}}
 $result=Evaluate "fetch('/photos').then(r=>r.json())"
 if($result.identity-ne 'chosen'){throw 'Cross-domain handoff did not switch the old application session'}
 $appNames=Evaluate "fetch('/fixture/cookie-names').then(r=>r.json()).then(d=>d.names)"
 if($appNames-contains 'nas_meta_session'){throw 'Management session cookie leaked to application subdomain'}
 $intent=([Uri]$entry.redirect_url).Query
 Go ($fixtureConfig.app+'/__garden/account-entry/finish'+$intent)
 if((Evaluate "fetch(location.href).then(r=>r.status===403)")-ne $true){throw 'Consumed handoff could be replayed'}
 Write-Output ('PASS: real Chrome HTTPS cross-subdomain handoff, host-only cookies, old identity replaced and replay rejected; '+$taskDir)
}finally{if($socket){$socket.Dispose()};if($process-and-not $process.HasExited){Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue}}
