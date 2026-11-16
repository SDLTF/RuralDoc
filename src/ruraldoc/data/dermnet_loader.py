import pandas as pd
from pathlib import Path


def load_dermnet_knowledge(path: str | Path) -> pd.DataFrame:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"DermNet knowledge file not found: {path}")
    return pd.read_csv(path)
