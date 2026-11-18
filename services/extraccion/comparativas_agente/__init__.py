"""Format-interpreting agent for comparativas (openspec comparativas-agente-formatos).

Runs behind COMPARATIVAS_AGENTE=on. The package exposes only ejecutar(...) (design 2);
robot_comparativas.procesar_comparativa keeps its signature and delegates to it.
"""

from .orquestador import ejecutar

__all__ = ["ejecutar"]
