$ErrorActionPreference = 'Stop'

if (!(Test-Path .env)) {
  Copy-Item .env.example .env
  Write-Host "Created .env from .env.example"
}

function Get-EnvValue {
  param(
    [string]$Key,
    [string]$DefaultValue
  )

  $line = Get-Content .env | Where-Object { $_ -match "^\s*$Key\s*=" } | Select-Object -First 1
  if (-not $line) {
    return $DefaultValue
  }

  $value = $line.Split('=', 2)[1].Trim()
  if ([string]::IsNullOrWhiteSpace($value)) {
    return $DefaultValue
  }
  return $value
}

function Stop-PortProcess {
  param([int]$Port)

  $listeners = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
  if (-not $listeners) {
    return
  }

  $pids = $listeners | Select-Object -ExpandProperty OwningProcess -Unique
  foreach ($procId in $pids) {
    try {
      Stop-Process -Id $procId -Force -ErrorAction Stop
      Write-Host "Stopped process $procId on port $Port"
    } catch {
      Write-Warning "Failed to stop process $procId on port ${Port}: $($_.Exception.Message)"
    }
  }
}

$serverPort = [int](Get-EnvValue -Key "SERVER_PORT" -DefaultValue "8888")
$wsPort = [int](Get-EnvValue -Key "WEBSOCKET_PORT" -DefaultValue "9000")

Stop-PortProcess -Port $serverPort
Stop-PortProcess -Port $wsPort

Write-Host "Starting AIWorkHelper-python in foreground mode..."
Write-Host "Logs will be printed to this terminal."
python -u -m app.run
