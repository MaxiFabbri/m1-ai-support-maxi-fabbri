import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


class MetricsLog:
    """Prepara las métricas de una consulta y las agrega a un archivo JSONL.

    Por ahora recibe los valores; todavía no mide tiempos, acumula tokens ni
    calcula costos. Cada consulta debe crear su instancia y llamar save una vez.
    """

    def __init__(self, path: Path | None = None, *, request_id: str | None = None):
        project_dir = Path(__file__).resolve().parent.parent
        self.path = Path(path) if path is not None else project_dir / "data" / "metrics.jsonl"
        self.request_id = request_id if request_id is not None else str(uuid4())
        self.timestamp = datetime.now(timezone.utc).isoformat()
        self.status = "pending"

        # None se guarda como null: un dato desconocido es distinto de cero.
        self.prompt_tokens: int | None = None
        self.completion_tokens: int | None = None
        self.total_tokens: int | None = None
        self.latency_s: float | None = None
        self.cost_usd: float | None = None

    def save(self) -> None:
        """Agrega una línea UTF-8 sin sobrescribir las consultas anteriores."""
        record = {
            "request_id": self.request_id,
            "timestamp": self.timestamp,
            "status": self.status,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "latency_s": self.latency_s,
            "cost_usd": self.cost_usd,
        }
        line = json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as file:
            file.write(line)
