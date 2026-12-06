"""Ejecuta la CLI y agrega resultados y métricas al historial unificado.

Uso desde la raíz del proyecto: python evals/runner.py
Cada corrida se nombra con los campos nombre y version del YAML elegido.
Cada caso pasa por el flujo completo de src/main.py y sus controles de seguridad.
stderr conserva el diagnóstico de la CLI. Cada resultado incluye los tokens,
tiempos y costos registrados por la aplicación. Al terminar todas las corridas,
genera el informe Markdown con summarize_evals para todo el historial utilizado.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import yaml
from dotenv import dotenv_values

from eval_data import encontrar_metrica, unificar_caso
from summarize_evals import main as generar_informe


PROJECT_DIR = Path(__file__).resolve().parents[1]
CATEGORIES = {"billing", "technical", "account", "other"}


def capturar_metadatos(dataset: Path, timeout: float, count: int,
                       prompt_path: Path | None = None) -> dict:
    """Identifica la corrida sin copiar el prompt, la configuración ni credenciales."""
    with (PROJECT_DIR / "config.toml").open("rb") as source:
        settings = tomllib.load(source)
    selected_prompt = PROJECT_DIR / (prompt_path if prompt_path is not None else settings["PROMPT_FILE"])
    prompt = yaml.safe_load(selected_prompt.read_text(encoding="utf-8-sig"))
    if not isinstance(prompt, dict) or any(
        not isinstance(prompt.get(field), str) or not prompt[field].strip()
        for field in ("nombre", "version")
    ):
        raise ValueError("El prompt debe incluir nombre y version como textos no vacíos.")
    name, version = prompt["nombre"].strip(), prompt["version"].strip()
    providers = settings.get("LLM_PROVIDERS")
    if not isinstance(providers, list) or not providers or any(
        not isinstance(provider, str) or not provider.strip() for provider in providers
    ):
        raise ValueError("LLM_PROVIDERS debe ser una lista no vacía de proveedores.")
    # Misma precedencia que load_dotenv en la aplicación: gana el entorno del proceso.
    environment = {**dotenv_values(PROJECT_DIR / ".env"), **os.environ}
    parameters = prompt.get("parameters")
    if not isinstance(parameters, dict):
        raise ValueError("El prompt debe incluir el mapa parameters.")
    return {
        "run_id": str(uuid4()),
        "run_name": f"{name}_{version}",
        "prompt": {"name": name, "version": version},
        "generation_parameters": {field: parameters[field] for field in
                                  ("temperature", "top_p", "max_output_tokens") if field in parameters},
        "model_order": [
            {"provider": provider.strip().lower(),
             "model": (environment.get(f"{provider.strip().upper()}_MODEL_ID") or "").strip() or None}
            for provider in providers
        ],
        "dataset": {"file": dataset.as_posix(), "sha256": hashlib.sha256(dataset.read_bytes()).hexdigest(),
                    "cases": count},
        "started_at": datetime.now(timezone.utc).isoformat(),
        "timeout_s": timeout,
    }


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


def ejecutar_caso(caso: dict, timeout: float, prompt_path: Path | None = None) -> dict:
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
        command = [sys.executable, str(PROJECT_DIR / "src" / "main.py")]
        if prompt_path is not None:
            command.extend(["--prompt", str(prompt_path)])
        command.extend(["--", caso["texto"]])
        proceso = subprocess.run(
            command,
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
    parser.add_argument("--output", type=Path, help="Historial JSONL; por defecto evals/results/all_results.jsonl.")
    parser.add_argument("--prompt", action="append", type=Path,
                        help="YAML de soporte. Repetí la opción para evaluar varios prompts por separado.")
    parser.add_argument("--timeout", type=float, default=300, help="Límite en segundos por caso (300).")
    args = parser.parse_args()
    if not 0 < args.timeout < float("inf"):
        parser.error("--timeout debe ser un número positivo y finito.")

    output = args.output or PROJECT_DIR / "evals" / "results" / "all_results.jsonl"
    global_metrics = PROJECT_DIR / "data" / "metrics.jsonl"
    fallos = 0
    try:
        casos = cargar_dataset(args.dataset)
        if args.prompt:
            prompt_paths = [(PROJECT_DIR / path).resolve() for path in args.prompt]
        else:
            with (PROJECT_DIR / "config.toml").open("rb") as source:
                default_prompt = tomllib.load(source)["PROMPT_FILE"]
            prompt_paths = [(PROJECT_DIR / default_prompt).resolve()]
        # Valida todos los archivos antes de iniciar la primera llamada a las APIs.
        runs = [(path, capturar_metadatos(args.dataset, args.timeout, len(casos), path))
                for path in prompt_paths]
        if output.resolve() in (args.dataset.resolve(), global_metrics.resolve()):
            raise ValueError("El historial debe ser distinto del dataset y del log de métricas de la aplicación.")
        if output.exists():
            with output.open(encoding="utf-8") as source:
                first_line = next((line for line in source if line.strip()), None)
            if first_line is not None:
                first_record = json.loads(first_line)
                if not isinstance(first_record, dict) or not all(
                    key in first_record for key in ("run_id", "run", "metrics")
                ):
                    raise ValueError("El destino debe contener únicamente registros del historial unificado.")
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("a", encoding="utf-8") as archivo:
            for index, (prompt_path, metadata) in enumerate(runs, 1):
                metadata["started_at"] = datetime.now(timezone.utc).isoformat()
                print(f"Corrida {index}/{len(runs)}: {metadata['run_id']} | "
                      f"{metadata['run_name']}", flush=True)
                for numero, caso in enumerate(casos, start=1):
                    offset = global_metrics.stat().st_size if global_metrics.exists() else 0
                    registro = ejecutar_caso(caso, args.timeout, prompt_path)
                    metric = None
                    try:
                        candidates = []
                        if global_metrics.exists():
                            with global_metrics.open("rb") as source:
                                source.seek(offset)
                                candidates = [json.loads(line) for line in source if line.strip()]
                        metric = encontrar_metrica(registro, candidates)
                    except (OSError, ValueError, KeyError, TypeError) as error:
                        # Incluso un timeout sin métricas conserva su resultado en el historial.
                        registro = {**registro, "metrics_error": str(error)}
                    registro = unificar_caso(registro, metadata, metric)
                    archivo.write(json.dumps(registro, ensure_ascii=False, allow_nan=False) + "\n")
                    archivo.flush()
                    if registro["error"] is not None:
                        fallos += 1
                    estado = "ERROR" if registro["error"] else "OK"
                    print(f"[{numero}/{len(casos)}] {caso['id']}: {estado}", flush=True)
    except (OSError, ValueError, KeyError, yaml.YAMLError) as error:
        parser.exit(2, f"No se pudo completar la corrida: {error}\n")

    print(f"Resultados: {output.resolve()}")
    print(f"Corridas ejecutadas: {len(runs)}. Casos ejecutados: {len(casos) * len(runs)}. "
          f"Casos con error: {fallos}.")
    print("\nGenerando el informe de evaluación...", flush=True)
    # El archivo ya está cerrado. Incluye también las corridas previas del mismo historial.
    # Un resumen que no alcanza los umbrales devuelve 1, pero igualmente genera el informe.
    generar_informe(["--results", str(output.resolve())])
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main())
