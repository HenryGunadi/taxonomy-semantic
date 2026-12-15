"""
config.py - Konfigurasi terpusat aplikasi Tahap 5.
Semua nilai bisa ditimpa lewat environment variable (lihat README.md).
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

# ---------------------------------------------------------------- Fuseki
FUSEKI_BASE = os.getenv("FUSEKI_BASE", "http://localhost:3030")
# Dataset berisi fakta eksplisit (T-Box + A-Box). Sesuai screenshot: /taxonomy/
DATASET_EXPLICIT = os.getenv("DATASET_EXPLICIT", "taxonomy")
# Dataset berisi fakta eksplisit + hasil penalaran (dibuat oleh setup_fuseki.py)
DATASET_REASONING = os.getenv("DATASET_REASONING", "taxonomy_inferred")

ENDPOINT_EXPLICIT = f"{FUSEKI_BASE}/{DATASET_EXPLICIT}/sparql"
ENDPOINT_REASONING = f"{FUSEKI_BASE}/{DATASET_REASONING}/sparql"
SPARQL_TIMEOUT = int(os.getenv("SPARQL_TIMEOUT", "60"))

# ---------------------------------------------------------------- Namespace
EX = "http://example.org/hukumtanah#"
ABOX = "http://example.org/abox/"

# ---------------------------------------------------------------- File data
# Aplikasi berada di subfolder tahap5_app/ di dalam proyek; file TTL dibaca dari folder induk (root proyek).
PROJECT_DIR = Path(os.getenv("PROJECT_DIR", BASE_DIR.parent))
TBOX_FILE = PROJECT_DIR / "ontology_tbox.ttl"
ABOX_FILE = PROJECT_DIR / "data_abox.ttl"
RULES_FILE = PROJECT_DIR / "ontology_tahap4_demo.ttl"   # berisi aturan SWRL + individu uji
LINKS_FILE = PROJECT_DIR / "links_sameas.ttl"           # tautan owl:sameAs ke Wikidata (opsional)
VERIFIKASI_FILE = PROJECT_DIR / "queries_verifikasi.rq"
DATA_DIR = BASE_DIR / "data"                            # keluaran penalaran
DATA_DIR.mkdir(exist_ok=True)
INFERRED_TTL = DATA_DIR / "inferred_only.ttl"
PROVENANCE_JSON = DATA_DIR / "inference_provenance.json"

# ---------------------------------------------------------------- Penalaran
# Domain/range DIMATIKAN secara default: A-Box hasil ekstraksi masih "berisik"
# (mis. Lembaga muncul sebagai subjek ex:mengadiliTerdakwa) sehingga inferensi
# domain/range akan menghasilkan tipe yang keliru.
INFER_DOMAIN_RANGE = os.getenv("INFER_DOMAIN_RANGE", "0") == "1"

# ---------------------------------------------------------------- Semantic search
SBERT_MODEL = os.getenv("SBERT_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
CACHE_DIR = BASE_DIR / ".cache"
TOP_K = int(os.getenv("TOP_K", "6"))
MAX_FACTS_PER_NODE = int(os.getenv("MAX_FACTS_PER_NODE", "25"))

# ---------------------------------------------------------------- LLM (opsional)
# Jika ANTHROPIC_API_KEY diisi, jawaban disusun LLM tetapi HANYA dari fakta graf.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "claude-sonnet-5-5")

# ---------------------------------------------------------------- Flask
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "5000"))
