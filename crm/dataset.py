"""Read the frozen data. Inputs and state are for proposers; labels are for the evaluator only."""
import json
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def read_jsonl(path):
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def load_set(data_dir, name):
    """Return (inputs, state) for a set. Deliberately never opens labels.jsonl."""
    base = Path(data_dir) / name
    return read_jsonl(base / "inputs.jsonl"), read_jsonl(base / "state.jsonl")


def load_labels(data_dir, name):
    """Evaluator and tests only."""
    return read_jsonl(Path(data_dir) / name / "labels.jsonl")
