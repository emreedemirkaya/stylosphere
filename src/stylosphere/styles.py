from pathlib import Path

import yaml
from pydantic import BaseModel

from stylosphere.config import ROOT


class Style(BaseModel):
    name: str
    enabled: bool = True
    description: str = ""
    formality: list[int] = [1, 5]          # [en düşük, en yüksek] resmiyet
    rules: list[str] = []
    feels_warmer_by: list[float] | None = None
    requires: dict[str, int] = {}
    recommended: dict[str, int] = {}


def load_styles(path: Path | None = None, only_enabled: bool = True) -> dict[str, Style]:
    path = path or ROOT / "config" / "styles.yaml"
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)["styles"]
    styles = {key: Style(**val) for key, val in raw.items()}
    return {k: s for k, s in styles.items() if s.enabled or not only_enabled}
from pathlib import Path

import yaml
from pydantic import BaseModel

from stylosphere.config import ROOT


class Style(BaseModel):
    name: str
    enabled: bool = True
    description: str = ""
    formality: list[int] = [1, 5]          # [en düşük, en yüksek] resmiyet
    rules: list[str] = []
    feels_warmer_by: list[float] | None = None
    requires: dict[str, int] = {}
    recommended: dict[str, int] = {}


def load_styles(path: Path | None = None, only_enabled: bool = True) -> dict[str, Style]:
    path = path or ROOT / "config" / "styles.yaml"
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)["styles"]
    styles = {key: Style(**val) for key, val in raw.items()}
    return {k: s for k, s in styles.items() if s.enabled or not only_enabled}