"""Ai-guard: ein Virenscanner in reinem Python.

Er kennt Millionen Schaedlinge an ihren Pruefsummen und Mustern (Signatur-Pakete aus ClamAV),
erkennt neue an ihrem Aufbau und Verhalten im Code (Regeln) und mit gelernten Modellen, packt
Archive und Dokumente aus und warnt vor Betrug. Er fuehrt nie etwas aus und braucht kein Netz.
"""

from .befund import GEFAHR, SAUBER, VORSICHT, Ergebnis, Fund
from .kern import Pruefer

__version__ = "2.0.2"
__all__ = ["GEFAHR", "SAUBER", "VORSICHT", "Ergebnis", "Fund", "Pruefer", "__version__"]
