# Source-only endpoint fixtures in isolated Chrome; no NAS requests or credential reads.
$ErrorActionPreference = 'Stop'
$browser = (Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe')
$taskDir = (Join-Path ([IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\system\runtime'))) ('setup-browser-'+(Get-Date -Format 'yyyyMMdd-HHmmss')))
New-Item -ItemType Directory -Path $taskDir | Out-Null
$debugPort = 19393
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
    if ($result.exceptionDetails) { throw ('Browser fixture evaluation failed: '+$result.exceptionDetails.exception.description) }
    return $result.result.value
}
try {
    try { Invoke-RestMethod "http://127.0.0.1:$debugPort/json/version" -TimeoutSec 1 | Out-Null; throw 'Debug port occupied' }
    catch { if ($_.Exception.Message -eq 'Debug port occupied') { throw } }
    $process=Start-Process -FilePath $browser -ArgumentList @('--headless=new','--no-first-run','--no-default-browser-check',"--remote-debugging-port=$debugPort","--user-data-dir=$taskDir\profile",'about:blank') -PassThru
    $pages=$null
    for($i=0;$i -lt 30;$i++){try{$pages=Invoke-RestMethod "http://127.0.0.1:$debugPort/json/list" -TimeoutSec 2;break}catch{Start-Sleep -Milliseconds 300}}
    if(-not $pages){throw 'Isolated browser unavailable'}
    $page=$pages|Where-Object {$_.type -eq 'page'}|Select-Object -First 1
    $socket=[Net.WebSockets.ClientWebSocket]::new();$socket.ConnectAsync([Uri]$page.webSocketDebuggerUrl,[Threading.CancellationToken]::None).GetAwaiter().GetResult()|Out-Null
    $source=[IO.File]::ReadAllText((Join-Path $PSScriptRoot '..\web\dashboard.js'))
    $literal=$source|ConvertTo-Json -Compress
    if((Evaluate "(()=>{new Function($literal);return true})()") -ne $true){throw 'Dashboard syntax failed'}
    $function=($source -split "`n")[0]|ConvertTo-Json -Compress
    if((Evaluate "(()=>{const run=new Function('window','location','app',$function+';return serviceURL(app)');const fixture={viewStatus:{apps:{immich:{public_origin_key:'immich'}},ports:{immich:32283}}};if(run(fixture,{hostname:'fixture.invalid'},'immich')!=='http://fixture.invalid:32283/')return false;fixture.viewStatus.apps.immich.public_url='https://photos.example.invalid/';return run(fixture,{hostname:'fixture.invalid'},'immich')==='https://photos.example.invalid/'})()") -ne $true){throw 'Configured application link failed'}
    Write-Output ('PASS: isolated Chrome source syntax and custom/external application links; '+$taskDir)
} finally {
    if($socket){$socket.Dispose()}
    if($process -and -not $process.HasExited){Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue}
}
