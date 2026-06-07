import json
import os
import re
from datetime import datetime

from src.parser.models import FacebookAdModel, FacebookProfileModel


def export_ad(model: FacebookAdModel, output_dir: str) -> str:
    os.makedirs(output_dir, exist_ok=True)

    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    safe_query = model.ad_archive_id.replace("/", "_")
    filename = f"{safe_query}_{ts}.json"
    path = os.path.join(output_dir, filename)

    with open(path, "w", encoding="utf-8") as f:
        json.dump(model.model_dump(mode="json", by_alias=True), f, indent=2, ensure_ascii=False)

    return path


def export_profile(model: FacebookProfileModel, output_dir: str) -> str:
    os.makedirs(output_dir, exist_ok=True)

    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", (model.page_name or model.page_id))
    filename = f"profile_{safe_name}_{ts}.json"
    path = os.path.join(output_dir, filename)

    with open(path, "w", encoding="utf-8") as f:
        json.dump(model.model_dump(mode="json"), f, indent=2, ensure_ascii=False)

    return path
