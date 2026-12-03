"""Ejecuta la CLI con el dataset y guarda una corrida, sin calcular scores.

Uso desde la raíz del proyecto: python evals/runner.py
Cada caso pasa por el flujo completo de src/main.py y sus controles de seguridad.
stderr conserva el diagnóstico y el consumo que imprime la CLI. Ese consumo
corresponde solo a la última llamada de soporte: el total de tokens y el costo
de toda la consulta todavía requieren instrumentación en la aplicación.
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter


PROJECT_DIR = Path(__file__).resolve().parents[1]
CATEGORIES = {"billing", "technical", "account", "other"}


def cargar_dataset(path: Path) -> list[dict]:
    """Valida todos los casos antes de empezar a consumir llamadas a las APIs."""
    casos = []
    ids = set()
    with path.open(encoding="utf-8") as archivo:
        for numero, linea in enumerate(archivo, start=1):
            if not linea.strip():
                continue
            try:
                caso = json.loads(linea)
            except json.JSONDecodeError as error:
                raise ValueError(f"JSON inválido en la línea {numero} del dataset.") from error
            if not isinstance(caso, dict) or any(
                not isinstance(caso.get(campo), str) or not caso[campo].strip()
                for campo in ("id", "texto", "categoria_esperada")
            ):
                raise ValueError(f"Faltan campos de texto válidos en la línea {numero}.")
            if caso["categoria_esperada"] not in CATEGORIES:
                raise ValueError(f"Categoría inválida en {caso['id']}.")
            if caso["id"] in ids:
                raise ValueError(f"ID duplicado: {caso['id']}.")
            ids.add(caso["id"])
            casos.append(caso)
    if not casos:
        raise ValueError("El dataset está vacío.")
    return casos


def ejecutar_caso(caso: dict, timeout: float) -> dict:
    """Ejecuta un caso y registra también rechazos, errores y tiempos agotados."""
    registro = {
        **caso,
        "fecha": datetime.now(timezone.utc).isoformat(),
        "categoria_obtenida": None,
        "respuesta": None,
        "confidence": None,
        "actions": None,
        "codigo_salida": None,
        "error": None,
        "stderr": "",
        "stdout": "",
    }
    inicio = perf_counter()
    try:
        proceso = subprocess.run(
            [sys.executable, str(PROJECT_DIR / "src" / "main.py"), "--", caso["texto"]],
            cwd=PROJECT_DIR,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        registro["codigo_salida"] = proceso.returncode
        registro["stderr"] = proceso.stderr
        registro["stdout"] = proceso.stdout
        if proceso.returncode != 0:
            registro["error"] = f"El programa terminó con código {proceso.returncode}; ver stderr."
        else:
            respuesta = json.loads(proceso.stdout)
            if (
                not isinstance(respuesta, dict)
                or respuesta.get("category") not in CATEGORIES
                or not isinstance(respuesta.get("answer"), str)
                or not respuesta["answer"].strip()
                or type(respuesta.get("confidence")) not in (int, float)
                or not 0 <= respuesta["confidence"] <= 1
                or not isinstance(respuesta.get("actions"), list)
                or any(not isinstance(action, str) for action in respuesta["actions"])
            ):
                raise ValueError("La salida no cumple el contrato answer, confidence, category y actions.")
            registro["categoria_obtenida"] = respuesta["category"]
            registro["respuesta"] = respuesta["answer"]
            registro["confidence"] = respuesta["confidence"]
            registro["actions"] = respuesta["actions"]
    except subprocess.TimeoutExpired:
        registro["error"] = f"La consulta superó el límite de {timeout} segundos."
    except (OSError, ValueError, TypeError) as error:
        registro["error"] = f"{type(error).__name__}: {error}"
    registro["latency_s"] = round(perf_counter() - inicio, 4)
    return registro


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=PROJECT_DIR / "evals" / "dataset.jsonl")
    parser.add_argument("--output", type=Path, help="Archivo nuevo para guardar los resultados JSONL.")
    parser.add_argument("--timeout", type=float, default=300, help="Límite en segundos por caso (300).")
    args = parser.parse_args()
    if not 0 < args.timeout < float("inf"):
        parser.error("--timeout debe ser un número positivo y finito.")

    fecha = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    output = args.output or PROJECT_DIR / "evals" / "results" / f"eval_{fecha}.jsonl"
    fallos = 0
    try:
        casos = cargar_dataset(args.dataset)
        output.parent.mkdir(parents=True, exist_ok=True)
        # Cada corrida usa un archivo nuevo para conservar los resultados anteriores.
        with output.open("x", encoding="utf-8") as archivo:
            for numero, caso in enumerate(casos, start=1):
                registro = ejecutar_caso(caso, args.timeout)
                archivo.write(json.dumps(registro, ensure_ascii=False, allow_nan=False) + "\n")
                archivo.flush()
                if registro["error"] is not None:
                    fallos += 1
                estado = "ERROR" if registro["error"] else "OK"
                print(f"[{numero}/{len(casos)}] {caso['id']}: {estado}", flush=True)
    except (OSError, ValueError) as error:
        parser.exit(2, f"No se pudo completar la corrida: {error}\n")

    print(f"Resultados: {output.resolve()}")
    print(f"Casos ejecutados: {len(casos)}. Casos con error: {fallos}.")
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main())
