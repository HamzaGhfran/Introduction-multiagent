import os
from dotenv import load_dotenv

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

MODEL_CONVERSATION = os.getenv("GEMINI_MODEL_CONVERSATION", "gemini-2.5-flash")
MODEL_EXTRACTION = os.getenv("GEMINI_MODEL_EXTRACTION", "gemini-2.5-flash-lite")

COVERAGE_THRESHOLD = float(os.getenv("COVERAGE_THRESHOLD", "0.70"))

NEO4J_URI = os.getenv("NEO4J_URI", "").strip()
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "")
NEO4J_DATABASE = os.getenv("NEO4J_DATABASE", "neo4j")
