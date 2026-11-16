import pandas as pd
from pathlib import Path


def load_diseases(path: str | Path) -> pd.DataFrame:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Disease file not found: {path}")
    return pd.read_csv(path)
