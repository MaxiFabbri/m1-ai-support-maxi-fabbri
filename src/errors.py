class ConsultaInvalidaError(Exception):
    """La consulta no se puede procesar. No se reintenta."""


class ContratoInvalidoError(Exception):
    """Se agotaron los intentos sin obtener una respuesta que cumpla el contrato."""


class RespuestaVaciaError(RuntimeError):
    """El proveedor respondió sin texto; se puede volver a consultar."""


class SolicitudFallidaError(RuntimeError):
    """Se agotaron los intentos ante fallos temporales del proveedor."""
