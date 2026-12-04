import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cli import SupportCLI
from errors import (
    ErrorAplicacion, ConsultaInvalidaError, ContratoInvalidoError,
    RespuestaVaciaError, SolicitudFallidaError, CredencialesInvalidasError,
    PermisoDenegadoError, LimiteSolicitudesError, ErrorConfiguracion,
    ProveedorNoDisponibleError, TiempoEsperaAgotadoError,
)


class CLIErrorTests(unittest.TestCase):
    def test_expected_errors_are_json_with_their_type_detail_and_status(self):
        cases = (
            (ErrorAplicacion("Error de la aplicación."), 500),
            (ConsultaInvalidaError("La consulta está vacía."), 400),
            (ContratoInvalidoError("Se agotaron los intentos."), 502),
            (RespuestaVaciaError("El proveedor no devolvió texto."), 502),
            (SolicitudFallidaError("El proveedor no estuvo disponible."), 502),
            (CredencialesInvalidasError("Credenciales rechazadas."), 401),
            (PermisoDenegadoError("Acceso al modelo denegado."), 403),
            (LimiteSolicitudesError("Se alcanzó un límite de uso."), 429),
            (ErrorConfiguracion("Falta configurar el modelo."), 500),
            (ProveedorNoDisponibleError("Servicio no disponible."), 503),
            (TiempoEsperaAgotadoError("Se agotó el tiempo de espera."), 504),
        )
        for error, status_code in cases:
            with self.subTest(error=type(error).__name__):
                stdout, stderr = io.StringIO(), io.StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    with self.assertRaises(SystemExit) as raised:
                        SupportCLI().show_error(error)
                self.assertEqual(raised.exception.code, 2)
                self.assertEqual(stdout.getvalue(), "")
                self.assertEqual(json.loads(stderr.getvalue()), {
                    "error": {
                        "type": type(error).__name__,
                        "detail": str(error),
                        "status_code": status_code,
                    }
                })

    def test_multiline_details_remain_one_jsonl_line(self):
        detail = 'Se agotaron los intentos.\nCampo "category" inválido.'
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit):
            SupportCLI().show_error(ContratoInvalidoError(detail))
        self.assertEqual(len(stderr.getvalue().splitlines()), 1)
        self.assertEqual(json.loads(stderr.getvalue())["error"]["detail"], detail)

    def test_unexpected_error_can_use_a_safe_message_without_losing_its_type(self):
        error = OSError("Detalle privado del sistema")
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit):
            SupportCLI().show_error(error, detail="No se pudo completar la consulta.")
        data = json.loads(stderr.getvalue())["error"]
        self.assertEqual(data["type"], "OSError")
        self.assertEqual(data["status_code"], 500)
        self.assertNotIn("Detalle privado", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
