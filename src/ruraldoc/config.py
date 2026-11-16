from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
PROCESSED_DIR = DATA_DIR / "processed"
RAW_DIR = DATA_DIR / "raw"
TEST_CASES_DIR = DATA_DIR / "test_cases"

# Disease-level knowledge (the KG side) is kept separate from the image index.
KNOWLEDGE_DIR = PROCESSED_DIR / "knowledge"
IMAGES_DIR = PROCESSED_DIR / "images"

DISEASES_CSV = KNOWLEDGE_DIR / "diseases.csv"
KG_EDGES_CSV = KNOWLEDGE_DIR / "kg_edges.csv"
DERMNET_KNOWLEDGE_CSV = KNOWLEDGE_DIR / "dermnet_knowledge.csv"
IMAGE_INDEX_CSV = IMAGES_DIR / "image_index.csv"
