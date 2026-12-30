"""Data shared by a source checkout and the PyInstaller application."""
from pathlib import Path
import sys


ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
SCREENSHOTS = ROOT / 'GOH_References' / 'Screenshots'
