"""El modelo del backend calcula variables con las mismas funciones del entrenamiento."""
import json
from pathlib import Path

import joblib
import numpy as np
import pytest

from app.errores import ErrorModelo
from app.modelo import ModeloPredictivo
from conftest import hacer_velas


class RedConstante:
    def predict(self, Z, verbose=0):
        return np.zeros((len(Z), 1))       # 0 en escala estandarizada → media de y en TR


def _preparar(tmp_path, version="A"):
    import dlf_comun as dlf
    pasos = 20
    grupos = [dlf.nombres_rezagos("r", pasos)] + ([dlf.nombres_rezagos(c, pasos) for c in ["dist_sma20", "vol20"]] if version == "B" else [])
    esc = dlf.EscaladorXY().ajustar(np.random.default_rng(0).normal(0, 0.03, (500, pasos, len(grupos))).astype("float32"),
                                    np.random.default_rng(1).normal(0.002, 0.03, 500), "TR")
    joblib.dump(esc, tmp_path / f"escalador_final_{version}.joblib")
    for s in (1, 2, 3):
        (tmp_path / f"cap11_{version}_LSTM_16_s{s}.keras").write_text("x")
    contrato = {"version_modelo": f"BTCUSDT-LSTM16-{version}-test",
                "entrada": {"tipo": "LSTM", "orden_columnas": [c for g in grupos for c in g]},
                "checkpoints": [f"/content/drive/x/cap11_{version}_LSTM_16_s{s}.keras" for s in (1, 2, 3)],
                "escalador": f"/content/drive/x/escalador_final_{version}.joblib",
                "regla": {"estrategia": "C", "delta": 0.001, "filtro_sma20": version == "B"}}
    (tmp_path / "contrato_variables.json").write_text(json.dumps(contrato))
    return esc


@pytest.mark.parametrize("version", ["A", "B"])
def test_prediccion_con_contrato(tmp_path, version):
    esc = _preparar(tmp_path, version)
    m = ModeloPredictivo(tmp_path, cargar_red=lambda ruta: RedConstante())
    velas = hacer_velas(n=200)
    p = m.predecir(velas)
    assert p["pronostico"] == pytest.approx(esc.media_y)
    assert p["senal_modelo"] == ("COMPRAR" if esc.media_y > 0.001 and (version == "A" or p["cierre"] > p["indicadores"]["sma20"]) else "EFECTIVO")
    assert p["indicadores"]["vol20"] is not None


def test_faltan_archivos(tmp_path):
    with pytest.raises(ErrorModelo, match="contrato"):
        ModeloPredictivo(tmp_path)
    _preparar(tmp_path)
    (tmp_path / "cap11_A_LSTM_16_s2.keras").unlink()
    with pytest.raises(ErrorModelo, match="checkpoint"):
        ModeloPredictivo(tmp_path, cargar_red=lambda r: RedConstante())


def test_pocas_velas(tmp_path):
    _preparar(tmp_path)
    m = ModeloPredictivo(tmp_path, cargar_red=lambda r: RedConstante())
    with pytest.raises(ErrorModelo):
        m.predecir(hacer_velas(n=15))


def test_mapa_neuronal_coincide_con_keras():
    """El recorrido paso a paso de la LSTM (para el mapa neuronal) debe dar lo mismo que Keras."""
    import numpy as np

    import dlf_comun as dlf
    from app.modelo import recorrer_red
    red = dlf.construir_red("LSTM", 16, 20, 1, 1e-3, semilla=7)
    Z = np.random.default_rng(0).normal(size=(1, 20, 1)).astype("float32")
    r = recorrer_red(red, Z)
    assert r["lstm"]["coincide_con_keras"] and len(r["lstm"]["memoria"]) == 20 and len(r["lstm"]["memoria"][0]) == 16
    assert [d["unidades"] for d in r["densas"]] == [8, 1]
    assert abs(r["salida_escalada"] - float(red.predict(Z, verbose=0)[0, 0])) < 1e-4


def test_lote_igual_a_dia_por_dia_sin_informacion_futura(tmp_path):
    """La prueba histórica rápida (lote) debe dar exactamente lo mismo que predecir() con las velas hasta cada día."""
    import dlf_comun as dlf
    from app.modelo import predecir_lote
    _preparar(tmp_path)
    red = dlf.construir_red("LSTM", 16, 20, 1, 1e-3, semilla=3)
    m = ModeloPredictivo(tmp_path, cargar_red=lambda r: red)
    velas = hacer_velas(n=140)
    lote = predecir_lote(m, velas)
    for i in (60, 95, 139):
        dia = m.predecir(velas[:i + 1])
        p = lote[dia["fecha_vela"]]
        assert p["pronostico"] == pytest.approx(dia["pronostico"], abs=1e-6)
        assert p["senal_modelo"] == dia["senal_modelo"]
        assert p["indicadores"]["rsi14"] == pytest.approx(dia["indicadores"]["rsi14"], abs=1e-6)
