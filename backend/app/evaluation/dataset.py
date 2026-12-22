from functools import lru_cache
import json
from pathlib import Path
from typing import Any


_DATASET_PATH = Path(__file__).parent / "datasets" / "synthetic-v1.json"


@lru_cache(maxsize=1)
def load_evaluation_dataset() -> dict[str, Any]:
    try:
        dataset = json.loads(_DATASET_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("The bundled evaluation dataset is invalid") from exc
    if (
        not isinstance(dataset, dict)
        or not isinstance(dataset.get("version"), str)
        or not isinstance(dataset.get("cases"), list)
        or not dataset["cases"]
    ):
        raise RuntimeError("The bundled evaluation dataset has an invalid shape")
    return dataset
