import importlib.util
import logging
import os
import threading
from pathlib import Path

from dotenv import load_dotenv
from google import genai

# ======================
# ENV
# ======================
BASE_DIR = Path(__file__).resolve().parent.parent.parent
LOCAL_CONFIG_PATH = BASE_DIR / "config_local.py"

load_dotenv()


def _load_local_config(config_path: Path):
    if not config_path.exists():
        return None

    try:
        spec = importlib.util.spec_from_file_location("config_local", config_path)
        if spec is None or spec.loader is None:
            raise RuntimeError("No se pudo crear el loader del archivo")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception as exc:
        raise RuntimeError(
            f"El archivo de configuracion local existe pero es invalido: {config_path}. "
            f"Detalle: {exc}"
        ) from exc


LOCAL_CONFIG = _load_local_config(LOCAL_CONFIG_PATH)


def _resolve_output_base_dir() -> Path:
    env_path = os.getenv("OUTPUT_BASE_DIR")
    if env_path:
        return Path(env_path).expanduser()

    if LOCAL_CONFIG is not None:
        local_value = getattr(LOCAL_CONFIG, "OUTPUT_BASE_DIR", None)
        if not local_value:
            raise RuntimeError(
                f"El archivo {LOCAL_CONFIG_PATH} existe pero no define OUTPUT_BASE_DIR. "
                "Agrega OUTPUT_BASE_DIR o define la variable de entorno OUTPUT_BASE_DIR."
            )
        return Path(local_value).expanduser()

    raise RuntimeError(
        f"No se encontro configuracion local de rutas. Falta {LOCAL_CONFIG_PATH} y no esta definida "
        "la variable de entorno OUTPUT_BASE_DIR. Copia config_local.example.py a config_local.py "
        "o define OUTPUT_BASE_DIR en el entorno."
    )


GEMINI_API_KEYS = os.getenv("GEMINI_API_KEYS")
if not GEMINI_API_KEYS:
    # Compatibilidad hacia atrás: intentar con GEMINI_API_KEY (singular)
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
    if not GEMINI_API_KEY:
        raise RuntimeError("Falta GEMINI_API_KEYS o GEMINI_API_KEY")
    GEMINI_API_KEYS = GEMINI_API_KEY

api_keys = [key.strip() for key in GEMINI_API_KEYS.split(",") if key.strip()]
if not api_keys:
    raise RuntimeError("GEMINI_API_KEYS está vacío")

# ======================
# MODELO IA
# ======================
PRIMARY_MODEL = "gemini-2.5-flash"
FALLBACK_MODEL = "gemini-3-flash-preview"
MODEL_NAME = PRIMARY_MODEL  # compatibilidad hacia atrás

CLIENTS = [genai.Client(api_key=key) for key in api_keys]
CLIENT = CLIENTS[0]  # default para compatibilidad hacia atrás

_logger = logging.getLogger(__name__)

# Round-robin counter para distribuir load entre clientes
_client_index = 0
_client_lock = threading.Lock()

def get_next_client():
    global _client_index
    with _client_lock:
        client = CLIENTS[_client_index]
        _client_index = (_client_index + 1) % len(CLIENTS)
    return client

def generate_with_fallback(
    client, contents, config=None, *, fallback_config=None, primary_model=None, fallback_model=None,
):
    """fallback_config replaces config only on the fallback call (models may need different
    settings); without it the fallback reuses config. primary_model/fallback_model override
    PRIMARY_MODEL/FALLBACK_MODEL for this call only (the comparativas agent, task 1.27); every
    other caller leaves them unset."""
    primario = primary_model or PRIMARY_MODEL
    respaldo = fallback_model or FALLBACK_MODEL
    kwargs = {"model": primario, "contents": contents}
    if config is not None:
        kwargs["config"] = config
    try:
        return client.models.generate_content(**kwargs)
    except Exception as exc:
        _logger.warning("Modelo primario %s falló (%s) — reintentando con %s", primario, exc, respaldo)
        kwargs["model"] = respaldo
        if fallback_config is not None:
            kwargs["config"] = fallback_config
        return client.models.generate_content(**kwargs)

# ======================
# COMPARATIVAS: AGENTE
# ======================
def comparativas_agente_activo() -> bool:
    """COMPARATIVAS_AGENTE=off|on (default off). With off, comparativas run the previous
    flow. Read on every call so a change in the environment needs no reload; an unknown
    value keeps the previous flow and logs a warning."""
    valor = os.getenv("COMPARATIVAS_AGENTE", "off").strip().lower()
    if valor == "on":
        return True
    if valor not in ("off", ""):
        _logger.warning(
            "COMPARATIVAS_AGENTE=%r no es valido (off|on); se usa off", valor
        )
    return False


# ======================
# PATHS
# ======================
DATA_DIR = BASE_DIR / "data"
OUTPUT_BASE = _resolve_output_base_dir()
# One folder per document type, one subfolder per client inside each.
LICITACIONES_OUTPUT_BASE = OUTPUT_BASE / "licitaciones-directas"
COMPARATIVAS_OUTPUT_BASE = OUTPUT_BASE / "comparativas"
ORDENES_COMPRA_OUTPUT_BASE = OUTPUT_BASE / "ordenes_compra"


def _safe_folder_value(raw_value: str, default_value: str) -> str:
    raw = str(raw_value).strip()
    if not raw:
        return ""

    limpio_chars = []
    prev_sep = False
    for ch in raw:
        if ch.isalnum() or ch in ("-", "_"):
            limpio_chars.append(ch)
            prev_sep = False
        elif not prev_sep:
            limpio_chars.append("_")
            prev_sep = True

    limpio = "".join(limpio_chars).strip("_")
    return limpio or default_value


def _ensure_dir(dir_path: Path, label: str) -> Path:
    try:
        dir_path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(f"No se pudo crear el directorio {label}: {dir_path}") from exc
    return dir_path


def _base_work_dir(
    base_dir: Path,
    origen_id: str = "",
    ensure_exists: bool = True,
) -> Path:
    current_dir = _ensure_dir(base_dir, "de salida") if ensure_exists else base_dir
    if origen_id.strip():
        origen_name = _safe_folder_value(origen_id, "ORIGEN")
        current_dir = current_dir / origen_name
        if ensure_exists:
            current_dir = _ensure_dir(current_dir, "del origen")

    return current_dir


def get_output_dir(
    base_dir: Path = OUTPUT_BASE,
    origen_id: str = "",
    ensure_exists: bool = True,
) -> Path:
    return _base_work_dir(base_dir, origen_id=origen_id, ensure_exists=ensure_exists)


def get_processed_dir(
    base_dir: Path = OUTPUT_BASE,
    origen_id: str = "",
    ensure_exists: bool = True,
) -> Path:
    base_work_dir = _base_work_dir(base_dir, origen_id=origen_id, ensure_exists=ensure_exists)
    processed_dir = base_work_dir / "Procesados"
    if ensure_exists:
        return _ensure_dir(processed_dir, "de procesados")
    return processed_dir


def get_tmp_dir(
    base_dir: Path = OUTPUT_BASE,
    origen_id: str = "",
) -> Path:
    base_work_dir = _base_work_dir(base_dir, origen_id=origen_id)
    return _ensure_dir(base_work_dir / "tmp", "temporal")
