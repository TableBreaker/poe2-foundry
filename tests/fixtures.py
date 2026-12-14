"""共享测试夹具。

全量离线库约 20MB JSON，加载一次约 2 秒，因此整个测试进程内只构造一个
ModDatabase 实例，各测试模块共享。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_DB = None


def get_db():
    """进程内唯一的 ModDatabase 实例。"""
    global _DB
    if _DB is None:
        from database import DATA_PATH, UNIQUES_PATH, ModDatabase

        _DB = ModDatabase(DATA_PATH, UNIQUES_PATH)
    return _DB


# --------------------------------------------------------------------------
# 从真实数据里取样本，避免测试硬编码某个赛季的具体名称/数量
# --------------------------------------------------------------------------
def ring_category(db) -> str:
    """一个必然存在的装备分类（戒指）。"""
    for c in db.categories:
        if "戒指" in c:
            return c
    return db.categories[0]


def base_source(db) -> str:
    """基础词缀来源（非精华/腐化）。"""
    for s in db.sources:
        if s == "基础":
            return s
    return db.sources[0]


def class_start_name(db) -> str:
    """一个职业起点名，用于天赋算点 BFS。"""
    return sorted(db.passive_class_starts)[0]


def class_start_node_id(db) -> str:
    return db.passive_class_starts[class_start_name(db)]


def neighbor_node_ids(db, node_id: str) -> list[str]:
    node = db.passive_nodes[node_id]
    return [n for n in (node.get("neighbors") or []) if n in db.passive_nodes]


def sample_skill_slug(db) -> str:
    return db.skills[0]["slug"]


def sample_unique_slug(db) -> str:
    return db.uniques[0]["slug"]
