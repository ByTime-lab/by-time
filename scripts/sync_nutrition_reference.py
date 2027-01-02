"""Install the ingredient and recipe references from one public commit."""
import argparse
import json
import re
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from functools import partial
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "data/nutrition_reference_source.json"
HOST_INDEX = ROOT / "integrations/chatgpt/ingredients.json"
MAX_BYTES = 2_000_000
PROJECT = "ByTime-lab/nutrition-data"
VALUES = ("name", "kcal", "protein", "carbs", "fat", "fiber")

sys.path.insert(0, str(ROOT))
from backend.catalog_reference import load_reference_foods
from backend.dish_reference import load_dish_references


FILES = (
    ("data/ingredients.csv", ROOT / "data/nutrition_reference.csv", load_reference_foods),
    ("data/chinese-dishes.json", ROOT / "data/chinese_dishes_reference.json", load_dish_references),
    ("data/research-dishes.json", ROOT / "data/research_dishes_reference.json", partial(load_dish_references, research=True)),
)


def source_url(commit, source):
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("请提供营养资料库完整的 40 位提交编号。")
    return f"https://raw.githubusercontent.com/{PROJECT}/{commit}/{source}"


def frozen_values(foods):
    if isinstance(foods, dict):
        foods = foods.values()
    return {food["id"]: tuple(food[k] for k in VALUES) for food in foods}


def host_index(path):
    # The transport-free host cannot read CSV files. Preserve the exact IDs,
    # preparation method and rounded reference units of the desktop source.
    rows = [[r["id"], *(r[k] for k in VALUES), r["source"]["preparation"]]
            for r in load_reference_foods(path)]
    return "[\n " + ",\n ".join(json.dumps(row,ensure_ascii=False,separators=(",",":"))
                              for row in rows) + "\n]\n"


def download(url):
    request = Request(url, headers={"User-Agent": "ByTime-nutrition-reference/1.0"})
    with urlopen(request, timeout=20) as response:
        if response.geturl() != url:
            raise ValueError("来源发生重定向，请核对仓库地址。")
        content = response.read(MAX_BYTES + 1)
    if not 0 < len(content) <= MAX_BYTES:
        raise ValueError("营养快照文件大小无效。")
    return content


def main():
    parser = argparse.ArgumentParser(description="从指定提交同步步时的离线营养快照。")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--commit", help="营养资料库完整的 Git 提交编号")
    action.add_argument("--verify", action="store_true", help="不联网，核对当前快照及校验和")
    parser.add_argument("--sha256", help="可选的食材 CSV 校验和")
    args = parser.parse_args()
    if args.verify:
        metadata = json.loads(LOCK.read_text(encoding="utf-8"))
        for source, target, load in FILES:
            pinned = metadata["files"][source]
            if pinned["url"] != source_url(metadata["commit"], source):
                raise ValueError("来源地址与固定版本不一致。")
            if sha256(target.read_bytes()).hexdigest() != pinned["sha256"]:
                raise ValueError(f"{source} 快照校验失败。")
            print(f"已验证 {source}，共 {len(load(target))} 项。")
        if HOST_INDEX.read_text(encoding="utf-8")!=host_index(FILES[0][1]):
            raise ValueError("对话助手的食材参考与桌面快照不一致。")
        return

    metadata = dict(repository=PROJECT, commit=args.commit, files={})
    with TemporaryDirectory(dir=LOCK.parent) as temporary:
        pending = []
        for source, target, load in FILES:
            url = source_url(args.commit, source)
            content = download(url)
            digest = sha256(content).hexdigest()
            if source == "data/ingredients.csv" and args.sha256 and digest != args.sha256.lower():
                raise ValueError("食材快照与指定校验和不同。")
            candidate = Path(temporary) / target.name
            candidate.write_bytes(content)
            updated = frozen_values(load(candidate))
            if target.exists():
                previous = frozen_values(load(target))
                if any(updated.get(key) != value for key, value in previous.items()):
                    raise ValueError(f"{source} 的旧编号或数值发生变化，需要处理已有记录的迁移。")
            metadata["files"][source] = dict(sha256=digest, url=url)
            pending.append((candidate, target, source, len(updated)))
        candidate_lock = Path(temporary) / LOCK.name
        index = Path(temporary) / HOST_INDEX.name
        index.write_text(host_index(pending[0][0]),encoding="utf-8",newline="\n")
        candidate_lock.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8", newline="\n")
        for candidate, target, source, count in pending:
            candidate.replace(target)
            print(f"已同步 {source}，共 {count} 项。")
        candidate_lock.replace(LOCK)
        index.replace(HOST_INDEX)


if __name__ == "__main__":
    main()
