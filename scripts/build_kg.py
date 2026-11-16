from ruraldoc.config import KG_EDGES_CSV
from ruraldoc.kg.graph_builder import build_graph_from_edges


def main() -> None:
    graph = build_graph_from_edges(KG_EDGES_CSV)
    print(f"Built KG with {graph.number_of_nodes()} nodes and {graph.number_of_edges()} edges")


if __name__ == "__main__":
    main()
