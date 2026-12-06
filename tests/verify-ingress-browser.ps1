param([Parameter(Mandatory=$true)][string]$RuntimeDirectory)
# Isolated Windows Chrome profile: real browser CORS/API reads only; no sync configuration changes.
$ErrorActionPreference = 'Stop'
$browser = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
$taskDir = (Join-Path $RuntimeDirectory 'runtime\ingress-browser-') + (Get-Date -Format 'yyyyMMdd-HHmmss')
New-Item -ItemType Directory -Path $taskDir | Out-Null
$debugPort = 19237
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
    try { Invoke-RestMethod "http://127.0.0.1:$debugPort/json/version" -TimeoutSec 1 | Out-Null; throw 'Debug port occupied' } catch { if ($_.Exception.Message -eq 'Debug port occupied') { throw } }
    $process = Start-Process -FilePath $browser -ArgumentList @('--headless=new','--disable-background-networking','--no-first-run','--no-default-browser-check',"--remote-debugging-port=$debugPort","--user-data-dir=$taskDir\profile",'about:blank') -PassThru
    for ($i=0;$i -lt 30;$i++) { try { $pages=Invoke-RestMethod "http://127.0.0.1:$debugPort/json/list" -TimeoutSec 2;break } catch { Start-Sleep -Milliseconds 200 } }
    $page=$pages|Where-Object {$_.type -eq 'page'}|Select-Object -First 1
    $socket=[Net.WebSockets.ClientWebSocket]::new();$socket.ConnectAsync([Uri]$page.webSocketDebuggerUrl,[Threading.CancellationToken]::None).GetAwaiter().GetResult()|Out-Null
    Invoke-CDP 'Page.enable' @{}|Out-Null
    Invoke-CDP 'Page.navigate' @{url='file:///C:/nas/system/runtime/ingress-ui-fixture.html'}|Out-Null
    for($i=0;$i -lt 60;$i++){Start-Sleep -Milliseconds 150;if((Evaluate 'window.fixtureReady===true') -eq $true){break}}
    if((Evaluate 'window.fixtureReady===true') -ne $true){throw 'Source fixture failed to render'}
    foreach($size in @(@{name='desktop';w=1440;h=1000;mobile=$false},@{name='mobile';w=390;h=844;mobile=$true})){
        Invoke-CDP 'Emulation.setDeviceMetricsOverride' @{width=$size.w;height=$size.h;deviceScaleFactor=1;mobile=$size.mobile}|Out-Null
        if((Evaluate "document.querySelector('#app-immich [data-action=open]').href==='https://photos.example.test/' && document.querySelector('#app-joplin [data-action=open]').href==='https://notes.example.test/'") -ne $true){throw 'Application links ignored configured HTTPS origins'}
        if((Evaluate 'document.documentElement.scrollWidth<=innerWidth+1') -ne $true){throw 'Source page overflows viewport'}
        if((Evaluate "!document.querySelector('.sidebar-footer').textContent.includes('Tailscale')") -ne $true){throw 'Navigation imposes a VPN requirement'}
        $shot=Invoke-CDP 'Page.captureScreenshot' @{format='png'};[IO.File]::WriteAllBytes("$taskDir\$($size.name).png",[Convert]::FromBase64String($shot.data))
    }
    @{state='PASS';scope='isolated source-only fixture, no authentication or public-network acceptance';checks=@('configured application HTTPS origins','desktop/mobile no overflow','provider-neutral navigation')}|ConvertTo-Json -Depth 5|Set-Content -Encoding UTF8 "$taskDir\result.json"
    Write-Output "PASS: ingress browser fixture. Evidence: $taskDir"
    Invoke-CDP 'Browser.close' @{}|Out-Null
} finally {
    if($socket){$socket.Dispose()}
    if($process -and -not $process.HasExited){Stop-Process -Id $process.Id -ErrorAction SilentlyContinue}
}
