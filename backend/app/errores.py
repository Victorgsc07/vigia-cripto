"""Excepciones específicas del agente. Cada una se registra en la tabla `errores` con un mensaje útil."""


class ErrorAgente(Exception):
    tipo = "error"
    pausa = False            # True → el agente deja de tomar decisiones hasta que una persona lo reanude


class ErrorDatosMercado(ErrorAgente):
    """MEXC no respondió, devolvió un límite de solicitudes o datos inconsistentes."""
    tipo = "api_mercado"
    pausa = True


class ErrorDatoAtrasado(ErrorAgente):
    """La última vela cerrada es más vieja que la antigüedad máxima permitida."""
    tipo = "dato_atrasado"
    pausa = True


class ErrorLLMNoDisponible(ErrorAgente):
    """Ollama detenido, sin respuesta o modelo no descargado."""
    tipo = "ollama_no_disponible"
    pausa = True


class ErrorRespuestaLLM(ErrorAgente):
    """El LLM devolvió JSON inválido o con acción, símbolo o fecha no permitidos."""
    tipo = "json_invalido"
    pausa = False


class ErrorModelo(ErrorAgente):
    """El modelo predictivo o el escalador no están disponibles o la predicción no es finita."""
    tipo = "modelo"
    pausa = True


class EventoDuplicado(ErrorAgente):
    """La vela ya fue procesada: no se procesa dos veces."""
    tipo = "evento_duplicado"
    pausa = False


class AgenteNoActivo(ErrorAgente):
    """Se pidió un ciclo con el agente pausado, detenido o bloqueado por riesgo."""
    tipo = "agente_no_activo"
    pausa = False


class ErrorOrdenReal(ErrorAgente):
    """MEXC rechazó o no confirmó una orden real (o de prueba). El agente se pausa para que una persona revise."""
    tipo = "orden_real"
    pausa = True
