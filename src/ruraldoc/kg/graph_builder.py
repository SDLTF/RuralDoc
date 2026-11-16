from pathlib import Path
import pandas as pd
import networkx as nx


def build_graph_from_edges(edges_path: str | Path) -> nx.DiGraph:
    edges_path = Path(edges_path)
    if not edges_path.exists():
        raise FileNotFoundError(f"KG edges file not found: {edges_path}")

    edges_df = pd.read_csv(edges_path)
    required = {"source", "relation", "target"}
    missing = required - set(edges_df.columns)
    if missing:
        raise ValueError(f"KG edges file missing columns: {missing}")

    graph = nx.DiGraph()
    for _, row in edges_df.iterrows():
        graph.add_edge(row["source"], row["target"], relation=row["relation"])
    return graph
