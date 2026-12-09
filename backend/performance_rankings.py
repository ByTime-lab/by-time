"""Rank curated public results within a single competition protocol and cohort."""

from datetime import date
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit


PUBLIC_SNAPSHOT = Path(__file__).resolve().parent.parent / "data/performance_leaderboards.json"
BOARD_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,95}\Z")
VISIBLE_RESULTS = 10


def _text(value, max_length):
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise ValueError("公开成绩榜有缺失或无效的说明字段。")
    return value.strip()


def _url(value):
    value = _text(value, 1000)
    if any(character.isspace() for character in value) or "\\" in value:
        raise ValueError("成绩来源链接格式无效。")
    parts = urlsplit(value)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.port not in (None, 443)):
        raise ValueError("成绩来源链接必须使用有效的 HTTPS 地址。")
    return value


def _finite(value):
    return type(value) is int or type(value) is float and math.isfinite(value)


def _class_scope(row):
    fields = {}
    if "division" in row:
        division = row["division"]
        if division not in ("men", "women"):
            raise ValueError("成绩榜性别组别无效。")
        fields["division"] = division
    if "weightClassKg" in row or "weightClassOpen" in row:
        weight = row.get("weightClassKg")
        open_class = row.get("weightClassOpen")
        if not fields or not _finite(weight) or not 0 < weight <= 300 or type(open_class) is not bool:
            raise ValueError("体重级别必须标明性别组别、公斤数及是否为以上级别。")
        fields.update(weightClassKg=weight, weightClassOpen=open_class)
    return fields


def _source(source):
    if not isinstance(source, dict):
        raise ValueError("请提供公开成绩出处。")
    published = _text(source.get("date"), 10)
    if date.fromisoformat(published).isoformat() != published:
        raise ValueError("成绩来源日期无效。")
    return {"name": _text(source.get("name"), 160), "url": _url(source.get("url")), "date": published}


def _entry(row, metric, origin):
    if not isinstance(row, dict):
        raise ValueError("成绩条目格式无效。")
    value = row.get("value")
    if (not _finite(value) or not metric["min"] <= value <= metric["max"]
            or metric.get("integer") and int(value) != value):
        raise ValueError("成绩超出指标范围或不符合单位。")
    entry = {"name": _text(row.get("name"), 120), "value": value, "origin": origin}
    if row.get("url") is not None:
        entry["url"] = _url(row["url"])
    return entry


def rank_board(board, metric, verified_entries=()):
    """Rank public and already verified results in exactly this board.

    A future trusted caller can pass verified results with a participantId, boardId,
    metric, protocol, cohort, loadKg and any applicable division and weight class.
    This helper checks the ranking scope, while proof, consent and membership
    verification remain the caller's responsibility.
    The local app only supplies the read-only public snapshot.
    """
    identifier = board.get("id") if isinstance(board, dict) else None
    if not isinstance(identifier, str) or not BOARD_ID.fullmatch(identifier):
        raise ValueError("公开成绩榜编号无效。")
    if board.get("metric") != metric["key"]:
        raise ValueError("成绩榜项目与指标不一致。")
    load = board.get("loadKg")
    if "loadKg" not in board or (metric.get("loadLabel") and (
            not _finite(load) or not 0 < load <= 1200
            or metric.get("loadOptions") and load not in metric["loadOptions"])):
        raise ValueError("成绩榜缺少准确的负重条件。")
    if not metric.get("loadLabel") and load is not None:
        raise ValueError("该成绩榜项目不适用负重分组。")

    class_fields = _class_scope(board)
    scope = {"id": board["id"], "metric": metric["key"],
             "protocol": _text(board.get("protocol"), 400), "cohort": _text(board.get("cohort"), 140),
             "loadKg": load, **class_fields}
    rows = board.get("entries")
    if not isinstance(rows, list) or not rows:
        raise ValueError("公开成绩榜需要至少一条成绩。")
    entries = [_entry(row, metric, "public") for row in rows]

    # Keep one best verified attempt per stable participant within this exact board.
    expected = {"boardId": scope["id"], "metric": scope["metric"], "protocol": scope["protocol"],
                "cohort": scope["cohort"], "loadKg": load}
    participants = {}
    direction = 1 if metric["smaller"] else -1
    for row in verified_entries:
        if (not isinstance(row, dict) or any(key not in row or row[key] != value for key, value in expected.items())
                or load is not None and not _finite(row["loadKg"]) or _class_scope(row) != class_fields):
            raise ValueError("验证成绩的项目、组别、规则或负重与榜单不一致。")
        participant = _text(row.get("participantId"), 120)
        entry = _entry(row, metric, "verified")
        prior = participants.get(participant)
        if prior is None or direction * entry["value"] < direction * prior["value"]:
            participants[participant] = entry

    entries.extend(participants.values())
    entries.sort(key=lambda entry: direction * entry["value"])
    # Use competition ranking for ties: 1, 1, 3. Keep whole ties at the cutoff.
    ranked, rank = [], 0
    prior_value = None
    for position, entry in enumerate(entries, start=1):
        if entry["value"] != prior_value:
            rank = position
            prior_value = entry["value"]
        if rank > VISIBLE_RESULTS:
            break
        ranked.append({**entry, "rank": rank})

    return {**scope, "title": _text(board.get("title"), 160), "source": _source(board.get("source")),
            "unit": metric["unit"], "smaller": metric["smaller"], "topValue": ranked[0]["value"],
            "entries": ranked}


def public_boards(metrics, path=PUBLIC_SNAPSHOT):
    try:
        with path.open(encoding="utf-8") as source:
            snapshot = json.load(source)
    except FileNotFoundError:
        return {}
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("boards"), list):
        raise ValueError("公开成绩快照格式无效。")

    by_metric, seen = {}, set()
    for board in snapshot["boards"]:
        key = board.get("metric") if isinstance(board, dict) else None
        if not isinstance(key, str) or key not in metrics:
            raise ValueError("公开成绩快照存在未知项目。")
        ranked = rank_board(board, metrics[key])
        if ranked["id"] in seen:
            raise ValueError("公开成绩快照存在重复榜单编号。")
        seen.add(ranked["id"])
        by_metric.setdefault(key, []).append(ranked)
    return by_metric
