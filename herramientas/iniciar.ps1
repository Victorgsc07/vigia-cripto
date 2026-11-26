# Abre TODO Vigía Cripto con un doble clic en VigiaCripto.bat:
#   1) revisa la instalación  2) enciende Ollama si está apagado  3) compila el panel si cambió
#   4) arranca el backend (que también sirve el panel)  5) abre http://localhost:8000 en el navegador
# Cerrar esta ventana apaga Vigía Cripto. Los mensajes quedan en logs\backend.log
$raiz  = Split-Path $PSScriptRoot -Parent
$back  = Join-Path $raiz "backend"
$front = Join-Path $raiz "frontend"
$logs  = Join-Path $raiz "logs"
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$host.UI.RawUI.WindowTitle = "Vigia Cripto (no cierres esta ventana mientras lo usas)"
function Paso($t) { Write-Host "· $t" -ForegroundColor Cyan }
function Falla($t) { Write-Host "`nERROR: $t" -ForegroundColor Red; Read-Host "Presiona Enter para salir"; exit 1 }

$py = @("$back\.venv\Scripts\python.exe", "$back\.venv\python.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $py -or -not (Test-Path "$back\.env") -or -not (Test-Path "$front\node_modules")) {
    Falla "Falta la instalación. Ejecuta herramientas\instalar.bat una vez y vuelve a abrir VigiaCripto.bat."
}

# ¿Ya está corriendo? Solo abre el navegador.
try {
    Invoke-RestMethod http://127.0.0.1:8000/api/salud -TimeoutSec 2 | Out-Null
    Paso "Vigia Cripto ya estaba encendido: abriendo el panel."
    Start-Process "http://localhost:8000"
    Start-Sleep -Seconds 2
    exit 0
} catch { }

Paso "Revisando Ollama (LLM local)..."
try { Invoke-RestMethod http://127.0.0.1:11434/api/version -TimeoutSec 3 | Out-Null }
catch {
    $o = "$env:LOCALAPPDATA\Programs\Ollama\ollama app.exe"
    if (Test-Path $o) { Start-Process -FilePath $o } else { Start-Process -FilePath "ollama" -ArgumentList "serve" -WindowStyle Minimized }
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 1
        try { Invoke-RestMethod http://127.0.0.1:11434/api/version -TimeoutSec 2 | Out-Null; break } catch { }
    }
}

$indice = Join-Path $front "dist\index.html"
$fuente = Get-ChildItem -Path "$front\src", "$front\index.html" -Recurse -File | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not (Test-Path $indice) -or $fuente.LastWriteTime -gt (Get-Item $indice).LastWriteTime) {
    Paso "Compilando el panel (solo cuando hubo cambios, ~15 s)..."
    Push-Location $front
    & npm.cmd run build --silent | Out-Null
    $c = $LASTEXITCODE
    Pop-Location
    if ($c -ne 0) { Falla "No se pudo compilar el panel (npm run build)." }
}

Paso "Abriendo el panel en cuanto el backend esté listo..."
Start-Job -ScriptBlock {
    for ($i = 0; $i -lt 120; $i++) {
        Start-Sleep -Seconds 1
        try { Invoke-RestMethod http://127.0.0.1:8000/api/salud -TimeoutSec 2 | Out-Null; Start-Process "http://localhost:8000"; return } catch { }
    }
} | Out-Null

Paso "Arrancando el backend con los modelos del laboratorio (~30 s)..."
Write-Host "  Panel: http://localhost:8000   ·   API: http://localhost:8000/docs" -ForegroundColor Green
Write-Host "  Para apagar Vigia Cripto, cierra esta ventana.`n" -ForegroundColor Yellow
$env:TF_CPP_MIN_LOG_LEVEL = "2"
$env:PYTHONIOENCODING = "utf-8"
Set-Location $back
& $py -m uvicorn app.main:app --port 8000 --log-level warning 2>&1 | ForEach-Object { "$_" } | Tee-Object -FilePath (Join-Path $logs "backend.log") -Append
