# Instalador de Vigía Cripto (Windows). Ejecutar desde la carpeta tradebot:
#   powershell -ExecutionPolicy Bypass -File .\instalar.ps1
# Es seguro volver a ejecutarlo: salta lo que ya esta hecho. Guarda todo en instalar.log
$ErrorActionPreference = "Stop"
$raiz  = Split-Path $PSScriptRoot -Parent
$back  = Join-Path $raiz "backend"
$front = Join-Path $raiz "frontend"
$venv  = Join-Path $back ".venv"
New-Item -ItemType Directory -Force -Path (Join-Path $raiz "logs") | Out-Null
Start-Transcript -Path (Join-Path $raiz "logs\instalar.log") -Append | Out-Null

function Paso($t) { Write-Host "`n=== $t ===" -ForegroundColor Cyan }
function Falla($t) { Write-Host "ERROR: $t" -ForegroundColor Red; Stop-Transcript | Out-Null; exit 1 }
function Revisar($t) { if ($LASTEXITCODE -ne 0) { Falla $t } }
function PythonVenv {
    foreach ($p in @("$venv\Scripts\python.exe", "$venv\python.exe")) { if (Test-Path $p) { return $p } }
    return $null
}

# ---------- 1. Python 3.12 / 3.11 ----------
Paso "1/6 Entorno de Python (3.11 o 3.12)"
$py = PythonVenv
if (-not $py) {
    $creado = $false
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($v in @("3.12", "3.11")) {
            $ok = $false
            try { & py "-$v" -c "import sys" 2>$null; $ok = ($LASTEXITCODE -eq 0) } catch { $ok = $false }
            if ($ok) { & py "-$v" -m venv $venv; Revisar "venv con Python $v"; $creado = $true; break }
        }
    }
    if (-not $creado) {
        $conda = @("$env:USERPROFILE\anaconda3\Scripts\conda.exe", "$env:USERPROFILE\miniconda3\Scripts\conda.exe") |
                 Where-Object { Test-Path $_ } | Select-Object -First 1
        if (-not $conda) { Falla "No hay Python 3.11/3.12 ni Anaconda. Instala Python 3.12 desde python.org." }
        Write-Host "Usando Anaconda ($conda) con conda-forge para crear Python 3.12 en backend\.venv"
        & $conda create -y -p $venv -c conda-forge --override-channels python=3.12 pip
        Revisar "conda create"
    }
    $py = PythonVenv
}
& $py --version

# ---------- 2. Dependencias de Python ----------
Paso "2/6 Dependencias de Python (TensorFlow pesa ~400 MB)"
& $py -m pip install --upgrade pip; Revisar "actualizar pip"
& $py -m pip install -r (Join-Path $back "requirements.txt"); Revisar "pip install"

# ---------- 3. Verificar modelo y pruebas ----------
Paso "3/6 Carga del modelo y pruebas automaticas"
Push-Location $back
& $py -c "import tensorflow as tf, keras; print('TensorFlow', tf.__version__, '| Keras', keras.__version__); from pathlib import Path; from app.modelo import ModeloPredictivo; m = ModeloPredictivo(Path('modelos')); print('Modelo cargado:', m.version, '|', len(m.redes), 'checkpoints')"
Revisar "cargar el modelo"
& $py -m pytest -q; Revisar "pytest"
Pop-Location

# ---------- 4. Secretos ----------
Paso "4/6 Secretos en backend\.env"
$envf = Join-Path $back ".env"
$tiene = (Test-Path $envf) -and (Select-String -Path $envf -Pattern '^LLM_API_KEY=\S+' -Quiet)
if ($tiene) { Write-Host ".env ya tiene secretos; no se tocan." }
else {
    Write-Host "Escribe la contrasena del usuario admin de la UI (minimo 10 caracteres; no se ve al teclear)."
    Push-Location $back; & $py -m app.herramientas generar-secretos --escribir; $c = $LASTEXITCODE; Pop-Location
    if ($c -ne 0) { Falla "generar-secretos" }
}

# ---------- 5. Frontend ----------
Paso "5/6 Node.js y dependencias del frontend"
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { Falla "No hay Node.js. Instala la version LTS (20 o superior) desde nodejs.org y vuelve a ejecutar." }
$nv = (& node -v).TrimStart("v"); Write-Host "Node $nv"
if ([int]($nv.Split(".")[0]) -lt 20) { Falla "Node $nv es viejo; necesitas 20 o superior." }
Push-Location $front; & npm install; $c = $LASTEXITCODE; Pop-Location
if ($c -ne 0) { Falla "npm install" }

# ---------- 6. Ollama ----------
Paso "6/6 Ollama y modelo llama3.2:3b (~2 GB)"
$ollama = Get-Command ollama -ErrorAction SilentlyContinue
if (-not $ollama) {
    $alt = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"
    if (Test-Path $alt) { $ollama = $alt } else { Falla "No encuentro ollama.exe. Abre la app de Ollama o reinstalala desde ollama.com." }
} else { $ollama = $ollama.Source }
& $ollama --version
$lista = ""; try { $lista = & $ollama list 2>$null | Out-String } catch { }
if ($lista -match "llama3\.2:3b") { Write-Host "llama3.2:3b ya esta descargado." }
else { & $ollama pull llama3.2:3b; Revisar "ollama pull" }

Write-Host "`nInstalacion completa. Ahora abre VigiaCripto.bat" -ForegroundColor Green
Stop-Transcript | Out-Null
