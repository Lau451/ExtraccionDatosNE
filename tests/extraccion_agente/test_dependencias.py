"""Guard of design.md section 2 (openspec comparativas-agente-formatos, task 1.2): the
comparativas agent belongs to extraccion_ia and never imports services.presupuestacion.
The two services talk through the database; validation owns the corrections table.
"""

import ast
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
AGENTE_ROOT = REPO_ROOT / "services" / "extraccion" / "comparativas_agente"
PROHIBIDO = "services.presupuestacion"


def _modulo_de(archivo: Path, raiz: Path) -> str:
    partes = archivo.relative_to(raiz).with_suffix("").parts
    return ".".join(partes[:-1] if partes[-1] == "__init__" else partes)


def _importados(archivo: Path, raiz: Path) -> list[str]:
    """Absolute names imported by the file, with relative imports resolved against raiz."""
    modulo = _modulo_de(archivo, raiz)
    paquete = modulo if archivo.name == "__init__.py" else modulo.rpartition(".")[0]
    nombres = []
    for nodo in ast.walk(ast.parse(archivo.read_text(encoding="utf-8"), filename=str(archivo))):
        if isinstance(nodo, ast.Import):
            nombres.extend(alias.name for alias in nodo.names)
        elif isinstance(nodo, ast.ImportFrom):
            base = nodo.module or ""
            if nodo.level:
                partes = paquete.split(".")
                prefijo = ".".join(partes[: len(partes) - (nodo.level - 1)])
                base = f"{prefijo}.{base}" if base else prefijo
            nombres.extend([base] if base else [])
            # "from services import presupuestacion" imports the package itself.
            nombres.extend(f"{base}.{alias.name}" for alias in nodo.names if base)
    return nombres


def _ofensores(raiz_agente: Path, raiz_repo: Path) -> list[str]:
    return [
        f"{archivo.relative_to(raiz_repo).as_posix()}: {nombre}"
        for archivo in sorted(raiz_agente.rglob("*.py"))
        for nombre in _importados(archivo, raiz_repo)
        if nombre == PROHIBIDO or nombre.startswith(PROHIBIDO + ".")
    ]


def test_agent_package_does_not_import_presupuestacion():
    assert AGENTE_ROOT.is_dir(), "el paquete comparativas_agente no existe (task 1.1)"
    assert _ofensores(AGENTE_ROOT, REPO_ROOT) == []


@pytest.mark.parametrize("linea", [
    "import services.presupuestacion",
    "import services.presupuestacion.extraccion.service as s",
    "from services.presupuestacion.extraccion import service",
    "from services import presupuestacion",
    "from ...presupuestacion import extraccion",
    "def f():\n    from services.presupuestacion.extraccion import service",
])
def test_guard_catches_every_way_of_importing_presupuestacion(tmp_path, linea):
    agente = tmp_path / "services" / "extraccion" / "comparativas_agente"
    agente.mkdir(parents=True)
    (agente / "modulo.py").write_text(linea + "\n", encoding="utf-8")

    assert _ofensores(agente, tmp_path) != []


@pytest.mark.parametrize("linea", [
    "import services.extraccion.config",
    "from services.presupuestacion_extra import x",
    "from . import modelos",
    "from ..config import comparativas_agente_activo",
])
def test_guard_allows_other_imports(tmp_path, linea):
    agente = tmp_path / "services" / "extraccion" / "comparativas_agente"
    agente.mkdir(parents=True)
    (agente / "modulo.py").write_text(linea + "\n", encoding="utf-8")

    assert _ofensores(agente, tmp_path) == []
