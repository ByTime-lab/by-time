"""Rebuild the small local nutrient snapshot from the public USDA SR Legacy CSV archive."""

import argparse
import csv
from hashlib import sha256
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile

from backend.meal_micronutrients import NUTRIENTS, REFERENCE


ARCHIVE_SHA256 = "b80817294b8850530aaedf2e515c02593b1824f763a0ff356e5c2081643e6fd0"


def extract(archive: Path):
    digest = sha256(archive.read_bytes()).hexdigest()
    if digest != ARCHIVE_SHA256:
        raise ValueError("原始压缩包与已核对的 USDA SR Legacy CSV 版本不符。")
    with REFERENCE.with_name("nutrition_reference.csv").open(encoding="utf-8", newline="") as source:
        values = {row["fdc_id"]: {} for row in csv.DictReader(source)}
    fields = {str(nutrient_id): field for nutrient_id, field, _, _, _ in NUTRIENTS}
    with ZipFile(archive) as bundle:
        member, = (name for name in bundle.namelist() if Path(name).name == "food_nutrient.csv")
        with TextIOWrapper(bundle.open(member), encoding="utf-8-sig", newline="") as source:
            for row in csv.DictReader(source):
                fdc_id = row["fdc_id"]
                field = fields.get(row["nutrient_id"])
                if fdc_id in values and field and row["amount"]:
                    if field in values[fdc_id]:
                        raise ValueError(f"食材 {fdc_id} 的 {field} 参考值重复。")
                    values[fdc_id][field] = row["amount"]
    with REFERENCE.open("w", encoding="utf-8", newline="") as result:
        writer = csv.DictWriter(result, ["fdc_id", *fields.values()], lineterminator="\n")
        writer.writeheader()
        for fdc_id in sorted(values, key=int):
            writer.writerow({"fdc_id": fdc_id, **values[fdc_id]})
    print(f"已提取 {sum(bool(row) for row in values.values())} 个食材的公开参考值。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    extract(parser.parse_args().archive)
