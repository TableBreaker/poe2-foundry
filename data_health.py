#!/usr/bin/env python3
"""P2F 离线知识库自检。

把「数据结构不变量」集中到一处，供两边复用：

  1. **抓取收尾**：`python3 data_health.py` —— 重跑 `scrape_poe2db_*.py` 之后跑一遍，
     有 error 就退出码 1，避免把半截数据带进仓库。
  2. **测试**：`tests/test_knowledge_base.py` 直接断言零 error。

只校验**结构与引用完整性**（字段是否齐全、图引用可解析、索引是否自洽、资源是否落地），
不校验会随赛季变动的具体数值——所以刷新数据不会误报，真坏了才会响。

退出码：0 = 没有 error（warn 不算失败）；1 = 至少一个 error；2 = 数据都读不出来。
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent

ERROR = "error"
WARN = "warn"

# 规模下限：数据被截断/清空时才会触发，读的是“这个库还在不在”，不是具体版本
MIN_COUNTS = {
    "mods": (15000, "装备词缀"),
    "uniques": (400, "暗金装备"),
    "skills": (900, "技能宝石"),
    "keywords": (700, "机制词条"),
    "passives": (4500, "天赋节点"),
    "anoints": (800, "涂油配方"),
    "ascendancies": (20, "升华职业"),
    "emotions": (20, "液化情感"),
}

MOD_REQUIRED_FIELDS = (
    "category", "category_group", "category_slug", "source", "source_key",
    "affix_type", "name", "level", "text", "mod_family", "tags", "weight",
)

# 寻路不穿行的节点类型（升华孤岛 / 专精）
OFF_TREE_TYPES = ("升华天赋", "升华起点", "专精")

UNREACHABLE_TOLERANCE = 0.01  # 主树允许 1% 的不可达节点（数据源本身有孤点）
MISSING_ICON_TOLERANCE = 0.05  # 技能图标缺失超过 5% 才算 error


@dataclass(frozen=True)
class Issue:
    code: str
    level: str
    message: str

    def __str__(self) -> str:
        return f"[{self.level}] {self.code}: {self.message}"


def _error(code: str, message: str) -> Issue:
    return Issue(code=code, level=ERROR, message=message)


def _warn(code: str, message: str) -> Issue:
    return Issue(code=code, level=WARN, message=message)


def _sample(items, limit: int = 5) -> str:
    """把一长串问题压成一句话，避免自检刷屏。"""
    shown = [str(x) for x in list(items)[:limit]]
    rest = max(0, len(items) - limit)
    suffix = f" …（另有 {rest} 项）" if rest else ""
    return "、".join(shown) + suffix


# ---------------------------------------------------------------------------
# 各模块检查
# ---------------------------------------------------------------------------
def check_scale(db) -> list[Issue]:
    issues = []
    actual = {
        "mods": len(getattr(db, "mods", []) or []),
        "uniques": len(getattr(db, "uniques", []) or []),
        "skills": len(getattr(db, "skills", []) or []),
        "keywords": len(getattr(db, "keywords", []) or []),
        "passives": len(getattr(db, "passive_valid_list", []) or []),
        "anoints": len(getattr(db, "anoints", []) or []),
        "ascendancies": len(getattr(db, "ascendancies", []) or []),
        "emotions": len(getattr(db, "emotions", []) or []),
    }
    for key, (minimum, label) in MIN_COUNTS.items():
        count = actual[key]
        if count < minimum:
            issues.append(_warn(
                f"scale.{key}",
                f"{label}只有 {count} 条，低于预期下限 {minimum}（数据可能没抓全）",
            ))
    return issues


def check_mods(db) -> list[Issue]:
    issues = []
    mods = getattr(db, "mods", []) or []
    categories = set(getattr(db, "categories", []) or [])

    missing_fields, bad_text, bad_weight, unknown_category, bad_family = [], [], [], [], []
    for i, m in enumerate(mods):
        absent = [f for f in MOD_REQUIRED_FIELDS if f not in m]
        if absent:
            missing_fields.append(f"#{i} 缺 {absent}")
            continue
        if not str(m.get("text") or "").strip():
            bad_text.append(f"#{i}")
        if not isinstance(m.get("weight"), (int, float)):
            bad_weight.append(f"#{i} weight={m.get('weight')!r}")
        if categories and m.get("category") not in categories:
            unknown_category.append(f"#{i} {m.get('category')!r}")
        if not isinstance(m.get("mod_family"), list):
            bad_family.append(f"#{i} {type(m.get('mod_family')).__name__}")

    if missing_fields:
        issues.append(_error("mod.required_fields", f"词缀缺字段：{_sample(missing_fields)}"))
    if bad_text:
        issues.append(_error("mod.empty_text", f"词缀文本为空：{_sample(bad_text)}"))
    if bad_weight:
        issues.append(_error("mod.weight_not_numeric", f"词缀权重非数值：{_sample(bad_weight)}"))
    if unknown_category:
        issues.append(_error("mod.category_unknown", f"词缀分类不在分类表里：{_sample(unknown_category)}"))
    if bad_family:
        issues.append(_error("mod.family_not_list", f"mod_family 不是列表：{_sample(bad_family)}"))
    return issues


def check_uniques(db) -> list[Issue]:
    issues = []
    uniques = getattr(db, "uniques", []) or []
    tags: dict = getattr(db, "unique_tags", {}) or {}

    no_identity, seen, duplicated = [], set(), []
    for u in uniques:
        if not u.get("name") or not u.get("slug"):
            no_identity.append(u.get("name") or u.get("slug") or "?")
            continue
        if u["slug"] in seen:
            duplicated.append(u["slug"])
        seen.add(u["slug"])

    if no_identity:
        issues.append(_error("unique.missing_identity", f"暗金缺名称或 slug：{_sample(no_identity)}"))
    if duplicated:
        issues.append(_error("unique.duplicate_slug", f"暗金 slug 重复：{_sample(duplicated)}"))

    orphans = [slug for slug in tags if slug not in seen]
    if orphans:
        issues.append(_error(
            "unique.tag_orphan",
            f"自定义标签挂在不存在的暗金上：{_sample(orphans)}",
        ))
    return issues


def check_skills(db) -> list[Issue]:
    issues = []
    skills = getattr(db, "skills", []) or []

    slugs = [s.get("slug") for s in skills]
    if any(not s for s in slugs):
        issues.append(_error("skill.missing_slug", "存在没有 slug 的技能"))
    duplicated = [s for s in set(slugs) if s and slugs.count(s) > 1]
    if duplicated:
        issues.append(_error("skill.duplicate_slug", f"技能 slug 重复：{_sample(duplicated)}"))

    ragged = []
    for s in skills:
        level_effect = s.get("level_effect") or {}
        headers = level_effect.get("headers") or []
        rows = level_effect.get("rows") or []
        if not headers or not rows:
            continue
        for r in rows:
            if len(r) != len(headers):
                ragged.append(f"{s.get('name')}({len(r)}≠{len(headers)})")
                break
    if ragged:
        issues.append(_error(
            "skill.level_table_ragged",
            f"1-40 级数值表行列不齐（会让倍率排行错位）：{_sample(ragged)}",
        ))
    return issues


def check_keywords(db) -> list[Issue]:
    issues = []
    keywords = getattr(db, "keywords", []) or []
    index: dict = getattr(db, "keywords_by_alias", {}) or {}

    incomplete = [
        kw.get("name") or "?"
        for kw in keywords
        if not kw.get("name") or not str(kw.get("description") or "").strip()
    ]
    if incomplete:
        issues.append(_error("keyword.incomplete", f"机制词条缺名称或释义：{_sample(incomplete)}"))

    if not index:
        issues.append(_error("keyword.alias_index_empty", "机制词条的别名索引是空的"))
    else:
        broken = []
        for alias, kw in index.items():
            aliases = kw.get("aliases") or [kw.get("name", "")]
            if alias not in aliases:
                broken.append(alias)
        if broken:
            issues.append(_error("keyword.alias_index_inconsistent", f"别名索引与词条不符：{_sample(broken)}"))
    return issues


def check_passive_tree(db) -> list[Issue]:
    issues = []
    nodes: dict = getattr(db, "passive_nodes", {}) or {}
    starts: dict = getattr(db, "passive_class_starts", {}) or {}
    valid = getattr(db, "passive_valid_list", []) or []

    dangling = []
    for node_id, node in nodes.items():
        for neighbor in node.get("neighbors") or []:
            if neighbor not in nodes:
                dangling.append(f"{node_id}→{neighbor}")
    if dangling:
        issues.append(_error("passive.dangling_neighbor", f"天赋节点引用了不存在的邻居：{_sample(dangling)}"))

    mismatched = [node_id for node_id, node in nodes.items() if node.get("id") != node_id]
    if mismatched:
        issues.append(_error("passive.node_id_mismatch", f"节点 id 与键不一致：{_sample(mismatched)}"))

    bad_starts = [f"{name}→{node_id}" for name, node_id in starts.items() if node_id not in nodes]
    if bad_starts:
        issues.append(_error("passive.class_start_invalid", f"职业起点指向不存在的节点：{_sample(bad_starts)}"))
    elif not starts:
        issues.append(_error("passive.class_start_missing", "没有任何职业起点，算点不可用"))

    unreachable = _unreachable_nodes(nodes, starts)
    if unreachable:
        ratio = len(unreachable) / max(1, len(valid))
        message = (
            f"{len(unreachable)} 个主树天赋从所有职业起点都不可达"
            f"（占 {ratio:.2%}）：{_sample(unreachable)}"
        )
        issues.append(
            _error("passive.unreachable", message) if ratio > UNREACHABLE_TOLERANCE
            else _warn("passive.unreachable", message)
        )
    return issues


def _unreachable_nodes(nodes: dict, starts: dict) -> list[str]:
    """从所有职业起点做 BFS，返回既不在 OFF_TREE_TYPES 也走不到的有名字节点。"""
    seeds = {node_id for node_id in starts.values() if node_id in nodes}
    seen = set(seeds)
    stack = list(seeds)
    while stack:
        current = stack.pop()
        for neighbor in nodes.get(current, {}).get("neighbors") or []:
            if neighbor in seen or neighbor not in nodes:
                continue
            if nodes[neighbor].get("node_type") in OFF_TREE_TYPES:
                continue
            seen.add(neighbor)
            stack.append(neighbor)

    return [
        f"{node_id}({node.get('name') or '?'})"
        for node_id, node in nodes.items()
        if node_id not in seen
        and node.get("node_type") not in OFF_TREE_TYPES
        and not node.get("is_dnt")
        and (node.get("name") or node.get("stats"))
    ]


def check_anoints(db) -> list[Issue]:
    issues = []
    anoints = getattr(db, "anoints", []) or []

    bad = []
    for a in anoints:
        name = a.get("name") or "?"
        if not str(a.get("recipe_str") or "").strip():
            bad.append(f"{name}(无配方串)")
            continue
        emotions = a.get("emotions_full")
        if not isinstance(emotions, list) or len(emotions) != 3:
            bad.append(f"{name}({len(emotions) if isinstance(emotions, list) else '?'} 瓶)")
    if bad:
        issues.append(_error("anoint.bad_recipe", f"涂油配方不是标准 3 瓶：{_sample(bad)}"))

    by_name = getattr(db, "anoints_by_name", None)
    if by_name is not None:
        missing = [a.get("name") for a in anoints if a.get("name") and a.get("name") not in by_name]
        if missing:
            issues.append(_error("anoint.index_missing", f"涂油名称索引缺项：{_sample(missing)}"))
    return issues


def check_ascendancies(db) -> list[Issue]:
    issues = []
    rows = getattr(db, "ascendancies", []) or []
    bad = [
        a.get("name") or "?"
        for a in rows
        if not a.get("name") or not a.get("slug") or not isinstance(a.get("nodes") or [], list)
    ]
    if bad:
        issues.append(_error("ascendancy.incomplete", f"升华缺名称/slug/节点列表：{_sample(bad)}"))
    return issues


def check_emotions(db) -> list[Issue]:
    rows = getattr(db, "emotions", []) or []
    bad = [e.get("name") or "?" for e in rows if not e.get("name")]
    if bad:
        return [_error("emotion.incomplete", f"液化情感缺名称：{_sample(bad)}")]
    return []


def check_assets(db, root: Path | None = None) -> list[Issue]:
    """引用的图片是否真的落在磁盘上——抓取中断时最容易出这种问题。"""
    if root is None:
        return []
    root = Path(root)

    icon_dir = root / "output" / "skills" / "icons"
    referenced = [
        Path(s["icon_file"]).name for s in (getattr(db, "skills", []) or []) if s.get("icon_file")
    ]
    missing = [name for name in referenced if not (icon_dir / name).exists()]
    if missing:
        ratio = len(missing) / max(1, len(referenced))
        message = f"技能图标缺失 {len(missing)}/{len(referenced)}：{_sample(missing)}"
        issue = _error("asset.skill_icon_missing", message) if ratio > MISSING_ICON_TOLERANCE \
            else _warn("asset.skill_icon_missing", message)
        return [issue]
    return []


def run_checks(db, root: Path | None = None) -> list[Issue]:
    """跑全部检查，返回问题清单（error 在前）。"""
    issues: list[Issue] = []
    for check in (
        check_scale, check_mods, check_uniques, check_skills, check_keywords,
        check_passive_tree, check_anoints, check_ascendancies, check_emotions,
    ):
        issues.extend(check(db))
    issues.extend(check_assets(db, root))
    issues.sort(key=lambda i: 0 if i.level == ERROR else 1)
    return issues


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def load_database():
    from database import DATA_PATH, UNIQUES_PATH, ModDatabase

    return ModDatabase(DATA_PATH, UNIQUES_PATH)


def format_report(db, issues: list[Issue]) -> str:
    counts = [
        ("装备词缀", len(getattr(db, "mods", []) or [])),
        ("暗金装备", len(getattr(db, "uniques", []) or [])),
        ("技能宝石", len(getattr(db, "skills", []) or [])),
        ("机制词条", len(getattr(db, "keywords", []) or [])),
        ("天赋节点", len(getattr(db, "passive_valid_list", []) or [])),
        ("涂油配方", len(getattr(db, "anoints", []) or [])),
        ("升华职业", len(getattr(db, "ascendancies", []) or [])),
        ("液化情感", len(getattr(db, "emotions", []) or [])),
    ]
    lines = ["P2F 离线库自检"]
    lines.append("  " + " · ".join(f"{label} {count:,}" for label, count in counts))
    errors = [i for i in issues if i.level == ERROR]
    warns = [i for i in issues if i.level == WARN]
    if not issues:
        lines.append("  ✓ 未发现问题（结构与引用完整性全部通过）")
    for issue in errors + warns:
        lines.append(f"  {issue}")
    lines.append(f"  共 {len(errors)} 个 error、{len(warns)} 个 warn")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="data_health.py",
        description="校验 P2F 离线知识库的结构与引用完整性（重跑爬虫后使用）",
    )
    parser.add_argument("--json", action="store_true", help="输出机器可读的 JSON")
    parser.add_argument("--no-assets", action="store_true", help="跳过图片落地检查")
    parser.add_argument("--quiet", action="store_true", help="只输出结论，不列明细")
    args = parser.parse_args(argv)

    try:
        db = load_database()
    except Exception as exc:  # 数据文件缺失/损坏
        print(f"[错误] 无法加载离线库：{exc}", file=sys.stderr)
        return 2

    issues = run_checks(db, None if args.no_assets else ROOT)
    errors = [i for i in issues if i.level == ERROR]

    if args.json:
        print(json.dumps(
            {"ok": not errors, "issues": [asdict(i) for i in issues]},
            ensure_ascii=False, indent=2,
        ))
    elif args.quiet:
        print(f"{'通过' if not errors else '未通过'}：{len(errors)} 个 error、{len(issues) - len(errors)} 个 warn")
    else:
        print(format_report(db, issues))

    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
