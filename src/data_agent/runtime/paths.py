"""Repository-local paths: no dependency on the original workspace."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SALES_DATA_PATH = PROJECT_ROOT / "data/sample_sales.json"
ENV_FILE = PROJECT_ROOT / ".env"
