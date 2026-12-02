# BlintChess at https://blintchess.com, served from this computer: the server, then the Cloudflare tunnel
# that carries blintchess.com to it. Ctrl+C stops both. The tunnel's settings are in
# ~/.cloudflared/config.yml (made once with `cloudflared tunnel login / create / route dns`).

$root = Split-Path $PSScriptRoot -Parent
$cf = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $cf) { $cf = "C:\Program Files (x86)\cloudflared\cloudflared.exe" }

$busy = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($busy) {
    Write-Host "Port 8000 is taken (process $($busy[0].OwningProcess)). Stop the old server first:"
    Write-Host "  Stop-Process -Id $($busy[0].OwningProcess)"
    exit 1
}

$server = Start-Process -FilePath "$root\.venv\Scripts\python.exe" -ArgumentList "-m", "coach.server" `
    -WorkingDirectory $root -NoNewWindow -PassThru
Write-Host "Server started (process $($server.Id)). Opening the tunnel: https://blintchess.com"
try {
    & $cf tunnel run blintchess
} finally {
    Stop-Process -Id $server.Id -ErrorAction SilentlyContinue
    Write-Host "Stopped."
}
