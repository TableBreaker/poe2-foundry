"""PoE2 离线图鉴的索引、检索、天赋寻路与词缀概率计算。"""
from __future__ import annotations
import json
import re
from collections import defaultdict, deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_PATH = ROOT / "output" / "poe2_mods.jsonl"
UNIQUES_PATH = ROOT / "output" / "uniques" / "poe2_uniques.jsonl"
UNIQUE_TAGS_PATH = ROOT / "output" / "uniques" / "unique_tags.json"
SKILLS_PATH = ROOT / "output" / "skills" / "poe2_skills.jsonl"
KEYWORDS_PATH = ROOT / "output" / "keywords" / "poe2_keywords.jsonl"
PASSIVE_GRAPH_PATH = ROOT / "output" / "passive_tree" / "poe2_passive_graph.json"
ASCENDANCIES_PATH = ROOT / "output" / "ascendancies" / "poe2_ascendancies.jsonl"
EMOTIONS_PATH = ROOT / "output" / "liquid_emotions" / "poe2_emotions.jsonl"
ANOINTS_PATH = ROOT / "output" / "liquid_emotions" / "poe2_anoints.jsonl"
BASES_PATH = ROOT / "output" / "bases" / "poe2_bases.jsonl"
VAAL_ENCHANTS_PATH = ROOT / "output" / "bases" / "poe2_vaal_enchants.jsonl"
CRAFTING_PATH = ROOT / "output" / "crafting" / "poe2_crafting.jsonl"

# 确定性黑话 / 外号 / 简繁同义词归一化（仅精确整词匹配的短词，避免误伤长词）
SLANG_EXACT_MAP: dict[str, str] = {
    "切": "消减预兆",
    "瓦": "腐化",
    "mom": "心灵升华",
    "eb": "异能魔力",
    "es": "能量护盾",
}

# 确定性黑话 / 外号 / 台服词映射（单次正则按长度降序匹配，避免嵌套替换）
SLANG_SUBSTR_MAP: dict[str, str] = {
    # 工艺 / 预兆
    "削切预兆": "消减预兆",
    "削切": "消减预兆",
    # 暗金外号
    "尿布头": "靛蓝之冠",
    "大血甲": "冈姆的壮志",
    "球杖": "阿多尼娅的自我",
    "银叉": "符文猎手的呼唤",
    "寡妇弓": "遗孀之雹",
    "小鸟弓": "骤雨之弦",
    "帝王杖": "暗影的重负",
    "女王杖": "阿兹里的统治",
    "狼杖": "森林灵像",
    "黑鸡爪": "幻梦者之掌",
    "鸡爪": "神圣之火",
    "大脸手": "毁面者",
    "中毒手": "毒疫之指",
    "女王手": "阿兹里的捷思",
    "智手": "智行之手",
    "偷盾手": "精华收割器",
    "雷弹项链": "暴风之语",
    "百属": "均衡之符",
    "卡戒": "卡兰德之触",
    "火花项链": "烈火繁花",
    "冰花项链": "黄昏花瓣",
    "狼头": "极地之眼",
    "极地之嗥": "极地之眼",
    "極地之嗥": "极地之眼",
    "盛怒手": "死神铰链",
    "扑杀手": "恐惧之翼",
    "药水衣": "幻梦曲",
    "华服": "无生之辱",
    "女王衣": "阿兹里的威权",
    "精魂法器": "明光丝缕",
    "打宝箭袋": "卡迪罗的赌局",
    "独创": "奇思妙想",
    "分叉矛": "纠缠之舌",
    "神巅矛": "天选之人",
    "女王矛": "阿兹里的蔑视",
    # 机制 / 台服常用词
    "撲殺": "终结",
    "扑杀": "终结",
    "爆伤": "暴击伤害",
}

_SLANG_SUBSTR_LOWER: dict[str, str] = {k.lower(): v for k, v in SLANG_SUBSTR_MAP.items()}
_SLANG_SUBSTR_RE = re.compile(
    "|".join(re.escape(k) for k in sorted(SLANG_SUBSTR_MAP, key=len, reverse=True)),
    re.IGNORECASE,
)


def normalize_query_text(text: str) -> str:
    """将单个检索词或短语中的玩家黑话、外号及简繁异体归一化为库内标准词。"""
    s = (text or "").strip()
    if not s:
        return ""
    exact = SLANG_EXACT_MAP.get(s.lower())
    if exact:
        return exact
    return _SLANG_SUBSTR_RE.sub(lambda m: _SLANG_SUBSTR_LOWER[m.group(0).lower()], s)


def normalize_keywords(keywords: list[str] | None) -> list[str]:
    """对关键词列表逐项执行黑话/外号归一化。"""
    out: list[str] = []
    for kw in keywords or []:
        norm = normalize_query_text(kw)
        if norm:
            out.append(norm)
    return out


# —— 技能宝石标签条（对照 poe2db 技能宝石页的关键词筛选）——
# 只用来给同次数的标签排个稳定顺序；实际展示按出现次数降序，常见标签排在前面。
SKILL_TAG_ORDER = [
    "伙伴", "光环", "冰霜", "印记", "危害", "双足飞龙形态", "变形", "召唤生物", "可重复",
    "吟唱", "命令", "咒祈", "图腾", "增益", "层数", "巨熊形态", "引爆", "弹药", "战吼",
    "打击", "投射物", "持续性技能", "持续时间", "捷", "攻击", "效果区域", "新星", "旅行",
    "旗帜", "条件", "植物技能与蔓生", "榴弹", "残片", "永久性", "法术", "法球", "混沌",
    "清算", "火焰", "物理", "狼人形态", "猛击", "融合", "触发", "诅咒", "近战", "连锁",
    "闪电", "非凡", "风暴", "风系", "秘术", "弓", "锤", "元素", "战矛", "战弩", "节杖", "原始",
]
_SKILL_TAG_CATEGORY_RE = re.compile(r"^类别\s*[:：]\s*")
_SKILL_TAG_NOISE_RE = re.compile(r"^(等级|Level|需求|Requires)\s*[:：]")


def normalize_skill_tag(raw: str) -> str:
    """把宝石卡片的标签行清洗成筛选用标签。

    辅助宝石的 `类别: 晕眩` 只留分类名 `晕眩`（玩家真正会去筛的词）；
    `等级: (1—20)` 这类属性行根本不是标签，直接丢掉。
    """
    tag = _SKILL_TAG_CATEGORY_RE.sub("", (raw or "").strip())
    if not tag or _SKILL_TAG_NOISE_RE.match(tag):
        return ""
    return tag


def skill_tags_of(skill: dict) -> set[str]:
    return {t for t in (normalize_skill_tag(x) for x in (skill.get("tags") or "").split(",")) if t}


class ModDatabase:
    def __init__(self, jsonl_path: Path, uniques_path: Path | None = None):
        if not jsonl_path.exists():
            raise FileNotFoundError(f"未找到词缀数据：{jsonl_path}")
        self.mods = [
            json.loads(line)
            for line in jsonl_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.categories = sorted({m["category"] for m in self.mods})
        self.groups = sorted({m["category_group"] for m in self.mods})
        self.sources = sorted({m["source"] for m in self.mods})

        u_path = uniques_path or UNIQUES_PATH
        if u_path.exists():
            self.uniques = [
                json.loads(line)
                for line in u_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        else:
            self.uniques = []
        self.unique_classes = sorted({u["item_class"] for u in self.uniques if u.get("item_class")})
        self.unique_tabs = sorted({u["tab"] for u in self.uniques if u.get("tab")})
        self.unique_tags_path = UNIQUE_TAGS_PATH
        self.unique_tags: dict[str, list[str]] = self._load_unique_tags()

        self.skills = self._load_jsonl(SKILLS_PATH)
        self.skills_by_slug = {s["slug"]: s for s in self.skills if s.get("slug")}
        # 标签条词表与每颗宝石的标签集合：启动时算一次，之后每次筛选都只是集合比对
        self.skill_tag_sets, self.skill_facets = self._build_skill_tag_index()
        self.keywords = self._load_jsonl(KEYWORDS_PATH)
        self.keywords_by_alias: dict[str, dict] = {}
        for kw in self.keywords:
            for a in kw.get("aliases") or [kw.get("name", "")]:
                if a:
                    self.keywords_by_alias[a] = kw

        # 天赋树图结构
        if PASSIVE_GRAPH_PATH.exists():
            pg = json.loads(PASSIVE_GRAPH_PATH.read_text(encoding="utf-8"))
            self.passive_nodes: dict[str, dict] = pg.get("nodes", {})
            self.passive_class_starts: dict[str, str] = pg.get("class_starts", {})
            self.passive_valid_list: list[dict] = [
                n for n in self.passive_nodes.values()
                if not n.get("is_dnt") and (n.get("name") or n.get("stats"))
            ]
            # 前端规划器需要的图元信息：职业组/升华起点/点数/轨道常量/分组圆心
            self.passive_meta: dict = pg.get("meta", {})
            self.passive_class_groups: list[dict] = pg.get("class_groups", [])
            self.passive_ascendancy_starts: dict[str, str] = pg.get("ascendancy_starts", {})
            self.passive_points: dict = pg.get("points", {})
            self.passive_constants: dict = pg.get("constants", {})
            self.passive_group_centers: dict = pg.get("group_centers", {})
        else:
            self.passive_nodes = {}
            self.passive_class_starts = {}
            self.passive_valid_list = []
            self.passive_meta = {}
            self.passive_class_groups = []
            self.passive_ascendancy_starts = {}
            self.passive_points = {}
            self.passive_constants = {}
            self.passive_group_centers = {}

        self.ascendancies = self._load_jsonl(ASCENDANCIES_PATH)
        self.emotions = self._load_jsonl(EMOTIONS_PATH)
        self.anoints = self._load_jsonl(ANOINTS_PATH)
        self.anoints_by_name = {a["name"]: a for a in self.anoints if a.get("name")}
        self.bases = self._load_jsonl(BASES_PATH)
        for b in self.bases:
            b["_metrics"] = self._parse_base_metrics(b)
        self.base_groups = list(dict.fromkeys(b["group"] for b in self.bases if b.get("group")))
        self.base_categories = list(dict.fromkeys(b["category"] for b in self.bases if b.get("category")))
        self.vaal_enchants = self._load_jsonl(VAAL_ENCHANTS_PATH)
        self.vaal_categories = list(dict.fromkeys(v["category"] for v in self.vaal_enchants if v.get("category")))
        self.crafting = self._load_jsonl(CRAFTING_PATH)
        self.crafting_categories = list(dict.fromkeys(c["category"] for c in self.crafting if c.get("category")))

    @staticmethod
    def _load_jsonl(path: Path) -> list[dict]:
        if not path.exists():
            return []
        return [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def _load_unique_tags(self) -> dict[str, list[str]]:
        if not self.unique_tags_path.exists():
            return {}
        try:
            data = json.loads(self.unique_tags_path.read_text(encoding="utf-8"))
            return {k: list(v) for k, v in data.items() if isinstance(v, list)}
        except Exception:
            return {}

    def set_unique_tags(self, slug: str, tags: list[str]) -> list[str]:
        cleaned = []
        for t in tags:
            t = str(t).strip()
            if t and t not in cleaned:
                cleaned.append(t)
        if cleaned:
            self.unique_tags[slug] = cleaned
        else:
            self.unique_tags.pop(slug, None)
        self.unique_tags_path.parent.mkdir(parents=True, exist_ok=True)
        self.unique_tags_path.write_text(
            json.dumps(self.unique_tags, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return cleaned

    def all_custom_unique_tags(self) -> list[str]:
        return sorted({t for tags in self.unique_tags.values() for t in tags})

    @staticmethod
    def _max_number(text: str) -> float:
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", text)]
        return max(nums) if nums else 0.0

    def list_metadata(self) -> dict:
        by_group = defaultdict(set)
        for m in self.mods:
            by_group[m["category_group"]].add(m["category"])
        return {
            "total_records": len(self.mods),
            "categories_by_group": {g: sorted(v) for g, v in sorted(by_group.items())},
            "sources": self.sources,
            "total_uniques": len(self.uniques),
            "unique_tabs": self.unique_tabs,
            "unique_classes": self.unique_classes,
            "unique_custom_tags": self.all_custom_unique_tags(),
            "total_skills": len(self.skills),
            "total_keywords": len(self.keywords),
            "total_passives": len(self.passive_valid_list),
            "total_ascendancies": len(self.ascendancies),
            "total_anoints": len(self.anoints),
            "total_bases": len(self.bases),
            "base_groups": self.base_groups,
            "base_categories": self.base_categories,
            "total_vaal_enchants": len(self.vaal_enchants),
            "vaal_categories": self.vaal_categories,
            "total_crafting": len(self.crafting),
            "crafting_categories": self.crafting_categories,
        }

    @staticmethod
    def _parse_base_metrics(b: dict) -> dict[str, float]:
        stats = b.get("stats") or {}
        def _num(val: str) -> float:
            nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", str(val))]
            if not nums:
                return 0.0
            return sum(nums) / len(nums) if "-" in str(val) or "—" in str(val) else nums[0]

        phys = _num(stats.get("物理伤害", ""))
        aps = _num(stats.get("每秒攻击次数", ""))
        crit = _num(stats.get("暴击率", ""))
        armour = _num(stats.get("护甲", ""))
        evasion = _num(stats.get("闪避值", ""))
        es = _num(stats.get("能量护盾", ""))
        ward = _num(stats.get("符文结界", ""))
        block = _num(stats.get("格挡几率", ""))
        spirit = _num(stats.get("精魂", ""))
        phys_dps = round(phys * aps, 1) if phys and aps else 0.0
        return {
            "phys_dps": phys_dps,
            "aps": aps,
            "crit": crit,
            "armour": armour,
            "evasion": evasion,
            "es": es,
            "ward": ward,
            "block": block,
            "spirit": spirit,
        }

    def search_bases(
        self,
        keywords: list[str] | None = None,
        group: str | None = None,
        category: str | None = None,
        min_req_level: int | None = None,
        max_req_level: int | None = None,
        has_implicit: bool = False,
        sort_by: str = "req_level",
        limit: int = 35,
    ) -> dict:
        """检索 1,827 件 PoE2 装备底材，支持按大类/部位/等级/固有词缀筛选，并按物理 DPS/护甲/闪避/护盾/暴击/攻速/需求等级排序。"""
        kws = [k.lower() for k in normalize_keywords(keywords)]
        g_filter = (group or "").strip()
        c_filter = (category or "").strip()
        matched = []
        for b in self.bases:
            if g_filter and b.get("group") != g_filter:
                continue
            if c_filter and b.get("category") != c_filter and c_filter.lower() not in (b.get("category_slug") or "").lower():
                continue
            lv = b.get("req_level")
            if min_req_level is not None and (lv is None or lv < min_req_level):
                continue
            if max_req_level is not None and (lv is not None and lv > max_req_level):
                continue
            if has_implicit and not (b.get("implicits") or b.get("granted_skills")):
                continue
            if kws:
                hay = " ".join([
                    b.get("name", ""),
                    b.get("name_en", ""),
                    b.get("group", ""),
                    b.get("category", ""),
                    b.get("requirements", ""),
                    " ".join(b.get("properties") or []),
                    " ".join(b.get("implicits") or []),
                    " ".join(b.get("explicits") or []),
                    " ".join(b.get("descriptions") or []),
                    " ".join(b.get("granted_skills") or []),
                ]).lower()
                if not all(k in hay for k in kws):
                    continue
            matched.append(b)

        sb = (sort_by or "req_level").strip().lower()
        if sb in ("phys_dps", "armour", "evasion", "es", "ward", "crit", "aps", "block", "spirit"):
            matched.sort(key=lambda x: ((x.get("_metrics") or {}).get(sb, 0.0), x.get("req_level") or 0), reverse=True)
        elif sb == "req_level_asc":
            matched.sort(key=lambda x: (x.get("req_level") if x.get("req_level") is not None else 999, x.get("name", "")))
        else:
            matched.sort(key=lambda x: (x.get("req_level") or 0, (x.get("_metrics") or {}).get("phys_dps", 0.0)), reverse=True)

        total = len(matched)
        out_items = []
        for b in matched[:limit]:
            row = {k: v for k, v in b.items() if k != "_metrics"}
            row["phys_dps"] = (b.get("_metrics") or {}).get("phys_dps", 0.0)
            out_items.append(row)
        return {
            "matched_count": total,
            "truncated": total > limit,
            "items": out_items,
        }

    def search_vaal_enchants(
        self,
        category: str | None = None,
        group: str | None = None,
        keywords: list[str] | None = None,
        limit: int = 60,
    ) -> dict:
        """检索全量 337 条瓦尔宝珠被腐化附魔（31 个装备与珠宝部位，普通/魔法/稀有/暗金通用）。"""
        kws = [k.lower() for k in normalize_keywords(keywords)]
        c_filter = (category or "").strip()
        g_filter = (group or "").strip()
        matched = []
        for v in self.vaal_enchants:
            if g_filter and v.get("group") != g_filter:
                continue
            if c_filter:
                c_low = c_filter.lower()
                if (
                    c_low != (v.get("category") or "").lower()
                    and c_low not in (v.get("category") or "").lower()
                    and c_low not in (v.get("category_slug") or "").lower()
                ):
                    continue
            if kws:
                hay = " ".join([
                    v.get("group", ""),
                    v.get("category", ""),
                    v.get("text", ""),
                    " ".join(v.get("tags") or []),
                ]).lower()
                if not all(k in hay for k in kws):
                    continue
            matched.append(v)
        total = len(matched)
        return {
            "matched_count": total,
            "truncated": total > limit,
            "note": "同部位底子无论普通/魔法/稀有/暗金品质，瓦尔宝珠腐化出附魔时均从对应部位池抽取。",
            "items": matched[:limit],
        }

    def search_crafting(
        self,
        keywords: list[str] | None = None,
        category: str | None = None,
        limit: int = 40,
    ) -> dict:
        """检索 PoE2 常规工艺物品（蜕变/点金/富豪/增幅/崇高/剥离/混沌/亵渎骨头及 27 种做装预兆）。"""
        kws = [k.lower() for k in normalize_keywords(keywords)]
        c_filter = (category or "").strip()
        matched = []
        for c in self.crafting:
            if c_filter and c.get("category") != c_filter:
                continue
            if kws:
                hay = " ".join([
                    c.get("name", ""),
                    c.get("name_en", ""),
                    c.get("category", ""),
                    c.get("restriction", ""),
                    c.get("summary_effect", ""),
                    " ".join(c.get("explicit_mods") or []),
                    c.get("description", ""),
                ]).lower()
                if not all(k in hay for k in kws):
                    continue
            matched.append(c)
        total = len(matched)
        return {
            "matched_count": total,
            "truncated": total > limit,
            "items": matched[:limit],
        }

    def search_anoints(
        self,
        keywords: list[str] | None = None,
        emotions: list[str] | None = None,
        anoint_only: bool = False,
        include_emotion_items: bool = False,
        limit: int = 30,
    ) -> dict:
        """检索液化情感涂油配方（957 条核心天赋，含 18 条涂油专属天赋），支持按天赋名/效果或按情感材料反查。"""
        kws = [k.lower() for k in normalize_keywords(keywords)]
        emos = [e.lower() for e in (emotions or []) if e]
        matched = []
        for a in self.anoints:
            if anoint_only and not a.get("anoint_only"):
                continue
            if emos:
                # 检查配方里是否包含指定的所有情感关键词（支持多瓶同名匹配计数）
                full_list = [x.lower() for x in (a.get("emotions_full") or [])]
                short_list = [x.lower() for x in (a.get("emotions_short") or [])]
                used = [False] * len(full_list)
                ok = True
                for want in emos:
                    found_idx = -1
                    for idx in range(len(full_list)):
                        if not used[idx] and (want in full_list[idx] or want in short_list[idx]):
                            found_idx = idx
                            break
                    if found_idx < 0:
                        ok = False
                        break
                    used[found_idx] = True
                if not ok:
                    continue
            blob = " ".join([
                a.get("name", ""),
                a.get("english_name", ""),
                a.get("recipe_str", ""),
                " ".join(a.get("stats") or []),
            ]).lower()
            if kws and not all(k in blob for k in kws):
                continue
            matched.append(a)
        out = {
            "matched_count": len(matched),
            "truncated": len(matched) > limit,
            "items": matched[:limit],
        }
        if include_emotion_items:
            out["emotion_items"] = self.emotions
        return out

    def get_ascendancy(self, name: str | None = None) -> dict:
        """获取指定升华（或基础职业下所有升华）的完整大小点、前置依赖链与效果；不传 name 时返回全部 27 个升华目录。"""
        if not name:
            return {
                "total": len(self.ascendancies),
                "items": [
                    {
                        "name": a["name"],
                        "slug": a["slug"],
                        "base_class": a["base_class"],
                        "english_name": a["english_name"],
                        "node_count": a["node_count"],
                    }
                    for a in self.ascendancies
                ],
            }
        q = name.strip().lower()
        hits = [
            a for a in self.ascendancies
            if q in a["name"].lower()
            or q in a["english_name"].lower()
            or q in a["base_class"].lower()
            or q == a["slug"].lower()
        ]
        if not hits:
            return {"error": f"未找到升华或职业 '{name}'", "available": [a["name"] for a in self.ascendancies]}
        return {"matched_count": len(hits), "items": hits}

    def search_passives(
        self,
        keywords: list[str] | None = None,
        node_type: str | None = None,
        ascendancy: str | None = None,
        limit: int = 30,
    ) -> dict:
        """检索天赋树节点（基石/核心/小天赋/升华/珠宝插槽），重要大点优先排前。"""
        kws = [k.lower() for k in normalize_keywords(keywords)]
        type_rank = {"基石天赋": 5, "核心天赋": 4, "升华天赋": 3, "珠宝插槽": 2, "专精": 1, "小天赋": 0}
        hits = []
        for n in self.passive_valid_list:
            if node_type and node_type != n.get("node_type"):
                continue
            if ascendancy and ascendancy not in (n.get("ascendancy") or ""):
                continue
            lines = [n.get("name", ""), n.get("ascendancy", ""), n.get("node_type", "")] + (n.get("stats") or [])
            blob = " ".join(lines).lower()
            if kws and not all(k in blob for k in kws):
                continue
            same_line = sum(1 for ln in lines if kws and all(k in ln.lower() for k in kws))
            score = (10 if same_line > 0 else 0) + type_rank.get(n.get("node_type", ""), 0)
            anoint = self.anoints_by_name.get(n["name"])
            row = {
                "id": n["id"],
                "name": n["name"],
                "node_type": n["node_type"],
                "ascendancy": n.get("ascendancy", ""),
                "stats": n.get("stats") or [],
                "x": n.get("x"),
                "y": n.get("y"),
            }
            if anoint:
                row["anoint_recipe"] = anoint["recipe_str"]
                row["anoint_only"] = anoint.get("anoint_only", False)
            hits.append((score, row))
        hits.sort(key=lambda x: (-x[0], x[1]["name"]))
        return {
            "matched_count": len(hits),
            "truncated": len(hits) > limit,
            "items": [x[1] for x in hits[:limit]],
        }

    def _resolve_passive_node(self, ref: str) -> str | None:
        ref = (ref or "").strip()
        if not ref:
            return None
        if ref in self.passive_nodes:
            return ref
        if ref in self.passive_class_starts:
            return self.passive_class_starts[ref]
        # 精确中文名匹配（优先主树节点：576 个天赋名重名，其中 64 个名字同时出现在
        # 升华与主树。若优先升华节点，算点会因升华孤岛无法连通而直接报错）
        priority = {"基石天赋": 5, "核心天赋": 4, "职业起点": 3, "珠宝插槽": 2, "小天赋": 2, "专精": 1, "升华天赋": 0, "升华起点": 0}
        exact = [n for n in self.passive_valid_list if n.get("name") == ref]
        if exact:
            exact.sort(key=lambda n: -priority.get(n.get("node_type", ""), 0))
            return exact[0]["id"]
        # 模糊包含匹配
        fuzzy = [n for n in self.passive_valid_list if ref in (n.get("name") or "")]
        if fuzzy:
            fuzzy.sort(key=lambda n: (-priority.get(n.get("node_type", ""), 0), len(n.get("name", ""))))
            return fuzzy[0]["id"]
        return None

    def shortest_passive_path(self, start: str, targets: list[str]) -> dict:
        """
        使用无向图 BFS 计算从起点（职业名/升华名/任意天赋节点）经过 1 个或多个目标天赋的最短路径与所需点数。
        多目标时采用多源 BFS 贪心连通（Steiner 树近似），自动复用已点路径以节省天赋点。
        """
        if not self.passive_nodes:
            return {"error": "未加载天赋树图结构数据"}

        start_id = self._resolve_passive_node(start)
        if not start_id:
            return {
                "error": f"未找到起点 '{start}'",
                "available_classes": sorted(self.passive_class_starts.keys())[:20],
            }

        target_ids = []
        unresolved = []
        for t in (targets or []):
            tid = self._resolve_passive_node(t)
            if tid:
                if tid not in target_ids:
                    target_ids.append(tid)
            else:
                unresolved.append(t)
        if unresolved:
            return {"error": f"以下目标天赋未找到：{unresolved}，请先用 search_passives 查准确名称或 ID"}
        if not target_ids:
            return {"error": "请至少提供一个目标天赋"}

        def bfs_from_set(sources: set[str], goal_set: set[str]) -> list[str] | None:
            q = deque(sources)
            parent: dict[str, str | None] = {s: None for s in sources}
            while q:
                cur = q.popleft()
                if cur in goal_set:
                    path = []
                    node = cur
                    while node is not None:
                        path.append(node)
                        node = parent[node]
                    path.reverse()
                    return path
                cur_node = self.passive_nodes.get(cur)
                if not cur_node:
                    continue
                for nb in cur_node.get("neighbors") or []:
                    if nb in parent:
                        continue
                    nb_node = self.passive_nodes.get(nb)
                    if not nb_node:
                        continue
                    # 寻路不穿行升华孤岛、专精节点以及其他职业的出生点
                    nt = nb_node.get("node_type", "")
                    if nb not in goal_set and nt in ("升华天赋", "升华起点", "专精", "职业起点"):
                        continue
                    parent[nb] = cur
                    q.append(nb)
            return None

        allocated: set[str] = {start_id}
        remaining: set[str] = set(target_ids) - allocated
        legs = []

        while remaining:
            path = bfs_from_set(allocated, remaining)
            if not path:
                return {
                    "error": f"无法在主天赋树上连通以下目标：{[self.passive_nodes[x]['name'] for x in remaining]}（可能是升华专属节点或未连通节点）"
                }
            reached = path[-1]
            remaining.remove(reached)
            new_nodes = [nid for nid in path if nid not in allocated]
            allocated.update(new_nodes)
            legs.append({
                "from": self.passive_nodes[path[0]]["name"] or path[0],
                "to": self.passive_nodes[reached]["name"] or reached,
                "to_id": reached,
                "added_points": len(new_nodes),
                "path": [
                    {
                        "id": nid,
                        "name": self.passive_nodes[nid].get("name", ""),
                        "node_type": self.passive_nodes[nid].get("node_type", ""),
                        "stats": self.passive_nodes[nid].get("stats") or [],
                    }
                    for nid in path
                ],
            })

        start_is_class = self.passive_nodes[start_id].get("node_type") == "职业起点"
        total_points = len(allocated) - (1 if start_is_class else 0)
        notables_on_path = [
            {"id": nid, "name": self.passive_nodes[nid]["name"], "node_type": self.passive_nodes[nid]["node_type"]}
            for nid in allocated
            if self.passive_nodes[nid].get("node_type") in ("基石天赋", "核心天赋", "珠宝插槽")
        ]

        return {
            "start": start,
            "start_node_id": start_id,
            "start_node_name": self.passive_nodes[start_id].get("name", ""),
            "targets": [self.passive_nodes[tid]["name"] for tid in target_ids],
            "total_points_required": total_points,
            "allocated_node_count": len(allocated),
            "notables_and_keystones_passed": notables_on_path,
            "legs": legs,
        }

    def format_unique_item(self, u: dict) -> dict:
        slug = u.get("slug", "")
        img_file = u.get("image_file") or ""
        img_web = f"/unique-images/{Path(img_file).name}" if img_file else ""
        granted = []
        for sk in (u.get("granted_skills") or []):
            s_icon = sk.get("icon_file") or ""
            granted.append({
                "slug": sk.get("slug", ""),
                "name": sk.get("name", ""),
                "icon_web_path": f"/skill-icons/{Path(s_icon).name}" if s_icon else "",
            })
        return {
            "slug": slug,
            "tab": u.get("tab"),
            "name": u.get("name"),
            "english_name": u.get("english_name", ""),
            "base_type": u.get("base_type"),
            "item_class": u.get("item_class"),
            "requirements": u.get("requirements"),
            "properties": u.get("properties") or [],
            "detailed_properties": u.get("detailed_properties") or [],
            "implicit_mods": u.get("implicit_mods") or [],
            "explicit_mods": u.get("explicit_mods") or [],
            "cultivated_mods": u.get("cultivated_mods") or [],
            "flavour_text": u.get("flavour_text", ""),
            "granted_skills": granted,
            "keywords_used": u.get("keywords_used") or [],
            "custom_tags": self.unique_tags.get(slug, []),
            "corrupted": u.get("corrupted", False),
            "url": u.get("url"),
            "image_web_path": img_web,
        }

    def get_unique_by_slug(self, slug: str) -> dict | None:
        for u in self.uniques:
            if u.get("slug") == slug:
                return self.format_unique_item(u)
        return None

    def get_skill_detail(self, slug: str) -> dict | None:
        s = self.skills_by_slug.get(slug)
        if not s:
            return None
        item = dict(s)
        icon_f = s.get("icon_file") or ""
        item["icon_web_path"] = f"/skill-icons/{Path(icon_f).name}" if icon_f else ""

        def resolve_list(slugs: list[str]) -> list[dict]:
            out = []
            for sl in slugs:
                ref = self.skills_by_slug.get(sl)
                if ref:
                    ic = ref.get("icon_file") or ""
                    out.append({
                        "slug": sl,
                        "name": ref.get("name", sl),
                        "gem_color": ref.get("gem_color", ""),
                        "category": ref.get("category", ""),
                        "description": (ref.get("description") or "").split("\n")[0][:90],
                        "icon_web_path": f"/skill-icons/{Path(ic).name}" if ic else "",
                    })
                else:
                    out.append({"slug": sl, "name": sl, "gem_color": "", "category": "", "description": "", "icon_web_path": ""})
            return out

        item["supported_by_items"] = resolve_list(s.get("supported_by") or [])
        item["supported_gems_items"] = resolve_list(s.get("supported_gems") or [])
        return item

    def search_skills(
        self,
        keywords: list[str] | None = None,
        category: str | None = None,
        gem_color: str | None = None,
        tags: list[str] | str | None = None,
        limit: int = 30,
        compact: bool = False,
    ) -> dict:
        """检索技能/宝石。

        tags：标签筛选项（AND 逻辑），对应前端 poe2db 式关键词条；
        limit<=0 表示返回全部命中（技能页一次铺完整个库）；
        compact=True 时只回列表卡片需要的字段（等级表/Supported By 交给详情接口）。
        """
        kws = [k.lower() for k in normalize_keywords(keywords)]
        if isinstance(tags, str):
            tag_list = [t for t in re.split(r"[,，\s]+", tags) if t]
        else:
            tag_list = [t for t in (tags or []) if t]
        matched = []
        for s in self.skills:
            if category and category != s.get("category"):
                continue
            if gem_color and gem_color not in (s.get("gem_color") or ""):
                continue
            if tag_list:
                have = self.skill_tag_sets.get(s.get("slug", ""), set())
                if not all(t in have for t in tag_list):
                    continue
            blob = " ".join([
                s.get("name", ""),
                s.get("english_name", ""),
                s.get("category", ""),
                s.get("gem_color", ""),
                s.get("type_line", ""),
                s.get("tags", ""),
                s.get("description", ""),
                " ".join(s.get("properties") or []),
                " ".join(s.get("explicit_mods") or []),
                " ".join(s.get("quality_mods") or []),
            ]).lower()
            if kws and not all(k in blob for k in kws):
                continue
            matched.append(self._skill_list_item(s) if compact else self._skill_full_item(s))
        items = matched[:limit] if limit and limit > 0 else matched
        return {
            "matched_count": len(matched),
            "total": len(self.skills),
            "truncated": bool(limit and limit > 0 and len(matched) > limit),
            "items": items,
        }

    def _build_skill_tag_index(self) -> tuple[dict[str, set[str]], list[dict]]:
        """预生成「slug → 标签集合」和筛选条词表（含出现次数）。

        词表按出现次数降序（常见标签先露脸），同次数用 poe2db 的展示顺序兜底。
        """
        counts: dict[str, int] = defaultdict(int)
        by_slug: dict[str, set[str]] = {}
        for s in self.skills:
            tags = skill_tags_of(s)
            if s.get("slug"):
                by_slug[s["slug"]] = tags
            for t in tags:
                counts[t] += 1
        order = {t: i for i, t in enumerate(SKILL_TAG_ORDER)}
        facets = [
            {"tag": t, "count": c}
            for t, c in sorted(counts.items(), key=lambda kv: (-kv[1], order.get(kv[0], len(SKILL_TAG_ORDER)), kv[0]))
        ]
        return by_slug, facets

    @staticmethod
    def _skill_icon_web_path(s: dict) -> str:
        icon_f = s.get("icon_file") or ""
        return f"/skill-icons/{Path(icon_f).name}" if icon_f else ""

    def _skill_full_item(self, s: dict) -> dict:
        item = dict(s)
        item["icon_web_path"] = self._skill_icon_web_path(s)
        return item

    def _skill_list_item(self, s: dict) -> dict:
        """列表卡片用的精简技能条目：去掉 1—40 级表和整份 Supported By，响应体积能小一个量级。"""
        desc = (s.get("description") or "").split("\n")[0].strip()
        if len(desc) > 96:
            desc = desc[:94] + "…"
        return {
            "slug": s.get("slug", ""),
            "name": s.get("name", ""),
            "english_name": s.get("english_name", ""),
            "category": s.get("category", ""),
            "gem_color": s.get("gem_color", ""),
            "type_line": s.get("type_line", ""),
            "tags": s.get("tags", ""),
            "description": desc,
            "explicit_mods": (s.get("explicit_mods") or [])[:3],
            "icon_web_path": self._skill_icon_web_path(s),
        }


    def rank_skills_by_level(
        self,
        level: int = 20,
        metric: str = "attack_multiplier",
        tag_filter: str | None = None,
        top_n: int = 20,
    ) -> dict:
        """
        全量扫描所有 1119 个宝石的 Level Effect 等级数值表，按指定等级和指标精确排序。
        metric:
          - 'attack_multiplier': 按指定等级的伤害倍率(%)降序排列（攻击技能核心指标）
          - 'spell_damage': 按指定等级的基础伤害数值（如 '造成 X - Y 伤害' 的均值）降序排列（法术技能核心指标）
          - 'mana': 按指定等级的魔力消耗降序排列
        """
        lv_str = str(level)
        ranked = []
        skip_cols = {"等级", "Requires 等级", "力量", "敏捷", "智慧", "魔力"}

        for g in self.skills:
            if tag_filter:
                blob = f"{g.get('type_line', '')} {g.get('tags', '')} {g.get('active_types', '')} {g.get('category', '')}"
                if tag_filter not in blob:
                    continue
            lv = g.get("level_effect") or {}
            headers = lv.get("headers") or []
            rows = lv.get("rows") or []
            target_row = None
            for r in rows:
                if r and r[0].strip() == lv_str:
                    target_row = r
                    break
            if not target_row:
                continue

            best_score = 0.0
            best_col = ""
            best_val = ""
            all_cols = {}

            for h, val in zip(headers[1:], target_row[1:]):
                if not val:
                    continue
                all_cols[h] = val
                if metric == "mana":
                    if h == "魔力":
                        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", val)]
                        if nums:
                            best_score, best_col, best_val = max(nums), h, val
                elif metric == "attack_multiplier":
                    if h in skip_cols or "%" not in val:
                        continue
                    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", val)]
                    if nums and max(nums) > best_score:
                        best_score, best_col, best_val = max(nums), h, val
                elif metric == "spell_damage":
                    if h in skip_cols or "%" in val:
                        continue
                    # 优先匹配带「伤害」的列（如 '造成 1 - 10 闪电伤害'）
                    if "伤害" not in h and "Damage" not in h:
                        continue
                    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", val.replace(",", " "))]
                    if nums:
                        avg = sum(nums) / len(nums)
                        if avg > best_score:
                            best_score, best_col, best_val = avg, h, val

            if best_score > 0:
                ranked.append((best_score, {
                    "name": g.get("name"),
                    "slug": g.get("slug"),
                    "category": g.get("category"),
                    "type_line": g.get("type_line"),
                    "tags": g.get("tags"),
                    "level": level,
                    "metric_column": best_col,
                    "metric_value": best_val,
                    "score": round(best_score, 2),
                    "level_row": all_cols,
                }))

        ranked.sort(key=lambda x: -x[0])
        return {
            "level": level,
            "metric": metric,
            "tag_filter": tag_filter,
            "scanned_gems": len(self.skills),
            "matched_count": len(ranked),
            "top_items": [x[1] for x in ranked[:top_n]],
        }

    def search_keywords(self, query: str, limit: int = 15) -> dict:
        q = normalize_query_text(query).lower()
        exact, partial = [], []
        for kw in self.keywords:
            aliases = [a.lower() for a in (kw.get("aliases") or [kw.get("name", "")])]
            if q in aliases or q == (kw.get("name") or "").lower():
                exact.append(kw)
            elif q in " ".join(aliases) or q in (kw.get("description") or "").lower():
                partial.append(kw)
        items = (exact + partial)[:limit]
        return {
            "matched_count": len(exact) + len(partial),
            "items": items,
        }

    # 内置 PoE2 同义词映射
    SYNONYM_MAP = {
        "生命": ["生命上限", "生命"],
        "生命值": ["生命上限", "生命"],
        "血量": ["生命上限", "生命"],
        "魔力": ["魔力上限", "魔力"],
        "蓝量": ["魔力上限", "魔力"],
        "护盾": ["能量护盾"],
        "ES": ["能量护盾"],
        "暴击": ["暴击率", "暴击几率", "暴击伤害"],
        "暴击率": ["暴击率", "暴击几率"],
        "输出": ["伤害", "暴击", "荆棘", "点燃", "流血", "中毒", "腐化之血", "异常"],
        "伤害": ["伤害", "荆棘", "点燃", "流血", "中毒", "腐化之血"],
        "吸血": ["生命偷取"],
        "反伤": ["荆棘"],
        "攻速": ["攻击速度", "技能速度"],
        "施法速度": ["施法速度", "技能速度"],
    }

    def search_mechanism(
        self,
        core_stat: str,
        goal: str = "伤害",
        scope: str = "all",
        limit_uniques: int | None = None,
        limit_mods: int | None = None,
        limit_skills: int | None = None,
    ) -> dict:
        limit_uniques = limit_uniques if limit_uniques is not None else 35
        limit_mods = limit_mods if limit_mods is not None else 40
        limit_skills = limit_skills if limit_skills is not None else 40
        stat_key = normalize_query_text(core_stat)
        goal_key = normalize_query_text(goal) if goal else ""
        stat_terms = self.SYNONYM_MAP.get(stat_key, [stat_key])
        goal_terms = self.SYNONYM_MAP.get(goal_key, [goal_key]) if goal_key else []
        mech_patterns = [
            ("缩放型", ["每"]),
            ("转化/附加型", ["相当于", "等同", "转化为", "附加", "造成"]),
            ("消耗/献祭型", ["消耗", "献祭"]),
        ]
        noise_phrases = (
            "生命偷取", "魔力偷取", "每秒再生", "每秒回复",
            "每击败", "每击中一名敌人获得", "吸纳为生命", "每秒失去",
        )

        out = {
            "core_stat": core_stat,
            "expanded_stat_terms": stat_terms,
            "goal": goal,
            "scope": scope,
        }

        # 1. 扫描暗金
        if scope in ("all", "equipment"):
            unique_hits = []
            for u in self.uniques:
                mod_lines = (
                    (u.get("implicit_mods") or [])
                    + (u.get("explicit_mods") or [])
                    + (u.get("cultivated_mods") or [])
                )
                matched_types = []
                matched_lines = []
                has_goal = False
                for ln in mod_lines:
                    if not any(st in ln for st in stat_terms):
                        continue
                    if any(np in ln for np in noise_phrases):
                        continue
                    for mtype, mwords in mech_patterns:
                        if any(mw in ln for mw in mwords):
                            if mtype not in matched_types:
                                matched_types.append(mtype)
                            if ln not in matched_lines:
                                matched_lines.append(ln)
                            if not goal_terms or any(gt in ln for gt in goal_terms):
                                has_goal = True
                if matched_lines:
                    score = (10 if has_goal else 0) + (3 if any(stat_terms[0] in l for l in matched_lines) else 0) + len(matched_lines)
                    fmt = self.format_unique_item(u)
                    unique_hits.append((score, {
                        "name": fmt["name"],
                        "base_type": fmt["base_type"],
                        "item_class": fmt["item_class"],
                        "requirements": fmt["requirements"],
                        "mechanism_types": matched_types,
                        "matched_lines": matched_lines,
                        "explicit_mods": fmt["explicit_mods"],
                        "cultivated_mods": fmt["cultivated_mods"],
                    }))
            unique_hits.sort(key=lambda x: (-x[0], x[1]["name"]))
            out["unique_matched_count"] = len(unique_hits)
            out["uniques"] = [x[1] for x in unique_hits[:limit_uniques]]

        # 2. 扫描普通/稀有/渎灵/增幅器词缀
        if scope in ("all", "equipment"):
            mod_grouped = defaultdict(list)
            for m in self.mods:
                txt = m["text"]
                if not any(st in txt for st in stat_terms):
                    continue
                if any(np in txt for np in noise_phrases):
                    continue
                hit_type = None
                for mtype, mwords in mech_patterns:
                    if any(mw in txt for mw in mwords):
                        hit_type = mtype
                        break
                if not hit_type:
                    continue
                if goal_terms and not any(gt in txt for gt in goal_terms) and hit_type != "消耗/献祭型":
                    continue
                key = (
                    hit_type,
                    m["source"],
                    m["affix_type"],
                    m["name"] or "-",
                    m["level"],
                    txt,
                    m["weight"],
                    "/".join(m["mod_family"]),
                )
                mod_grouped[key].append(m["category"])

            mod_items = []
            for (ht, src, at, name, lv, txt, w, fam), cats in sorted(mod_grouped.items()):
                mod_items.append({
                    "mechanism_type": ht,
                    "source": src,
                    "affix_type": at,
                    "name": name,
                    "level": lv,
                    "text": txt,
                    "weight": w,
                    "mod_family": fam,
                    "categories": sorted(set(cats)),
                })
            out["mod_matched_count"] = len(mod_items)
            out["mods"] = mod_items[:limit_mods]

        # 3. 扫描全量 1119 个技能/精神增益/辅助宝石
        if scope in ("all", "skills"):
            skill_hits = []
            for s in self.skills:
                s_lines = (
                    ([s.get("description")] if s.get("description") else [])
                    + (s.get("explicit_mods") or [])
                    + (s.get("quality_mods") or [])
                )
                matched_types = []
                matched_lines = []
                has_goal = False
                for ln in s_lines:
                    if not any(st in ln for st in stat_terms):
                        continue
                    if any(np in ln for np in noise_phrases):
                        continue
                    for mtype, mwords in mech_patterns:
                        if any(mw in ln for mw in mwords):
                            if mtype not in matched_types:
                                matched_types.append(mtype)
                            if ln not in matched_lines:
                                matched_lines.append(ln)
                            if not goal_terms or any(gt in ln for gt in goal_terms):
                                has_goal = True
                if matched_lines:
                    # 真正的自身属性缩放/转化（含「每…附加/提高/获得/总增」或「相当于/等同」）优先于「破损/粉碎敌人护甲」
                    is_true_scaling = any(
                        ("每" in l and any(w in l for w in ("附加", "提高", "获得", "总增", "造成")))
                        or any(w in l for w in ("相当于", "等同", "转化为"))
                        for l in matched_lines
                    )
                    is_enemy_break = all(("破损" in l or "粉碎" in l) and "每" not in l for l in matched_lines)
                    score = (
                        (20 if is_true_scaling else 0)
                        + (10 if has_goal else 0)
                        + (3 if any(stat_terms[0] in l for l in matched_lines) else 0)
                        - (8 if is_enemy_break else 0)
                        + len(matched_lines)
                    )
                    skill_hits.append((score, {
                        "slug": s.get("slug"),
                        "name": s.get("name"),
                        "category": s.get("category"),
                        "type_line": s.get("type_line"),
                        "tags": s.get("tags"),
                        "mechanism_types": matched_types,
                        "matched_lines": matched_lines,
                        "explicit_mods": s.get("explicit_mods") or [],
                    }))
            skill_hits.sort(key=lambda x: (-x[0], x[1]["name"]))
            out["skill_matched_count"] = len(skill_hits)
            out["skills"] = [x[1] for x in skill_hits[:limit_skills]]

        return out

    def search_uniques(
        self,
        keywords: list[str] | None = None,
        exclude_keywords: list[str] | None = None,
        item_class: str | None = None,
        tab: str | None = None,
        custom_tag: str | None = None,
        only_cultivated: bool = False,
        same_line_only: bool = False,
        limit: int = 40,
    ) -> dict:
        """检索传奇（暗金）装备，优先把所有关键词命中在同一条词缀内的装备排在最前面。"""
        matched = []
        kws_lower = [kw.lower() for kw in normalize_keywords(keywords)]
        ex_lower = [kw.lower() for kw in (exclude_keywords or []) if kw]

        for u in self.uniques:
            slug = u.get("slug", "")
            u_tags = self.unique_tags.get(slug, [])
            if tab and tab != u.get("tab"):
                continue
            if item_class and item_class not in (u.get("item_class") or "") and item_class not in (u.get("base_type") or ""):
                continue
            if custom_tag and custom_tag not in u_tags:
                continue
            if only_cultivated and not u.get("cultivated_mods"):
                continue

            lines = (
                [u.get("name", ""), u.get("base_type", ""), u.get("item_class", "")]
                + u_tags
                + (u.get("properties") or [])
                + (u.get("implicit_mods") or [])
                + (u.get("explicit_mods") or [])
                + (u.get("cultivated_mods") or [])
            )
            blob = " ".join(lines).lower()
            if kws_lower and not all(kw in blob for kw in kws_lower):
                continue
            if ex_lower and any(kw in blob for kw in ex_lower):
                continue

            # 计算单行精准命中数：所有关键词同时出现在同一条词缀里，权重远高于跨行拼凑
            same_line_hits = 0
            if kws_lower:
                for ln in lines:
                    ln_l = ln.lower()
                    if all(kw in ln_l for kw in kws_lower):
                        same_line_hits += 1
            if same_line_only and kws_lower and same_line_hits == 0:
                continue

            matched.append((same_line_hits, self.format_unique_item(u)))

        # 单行命中的装备优先排在前面，防止跨行噪音把核心暗金挤出 limit
        matched.sort(key=lambda x: -x[0])
        items = [x[1] for x in matched]

        return {
            "matched_count": len(items),
            "same_line_matched_count": sum(1 for s, _ in matched if s > 0),
            "truncated": len(items) > limit,
            "items": items[:limit],
        }

    def search_mods(
        self,
        keywords: list[str] | None = None,
        exclude_keywords: list[str] | None = None,
        category: str | None = None,
        category_group: str | None = None,
        source: str | None = None,
        affix_type: str | None = None,
        tag: str | None = None,
        mod_family: str | None = None,
        max_ilvl: int | None = None,
        min_number: float | None = None,
        limit: int = 80,
    ) -> dict:
        """按条件精确检索词缀，并按「来源/前后缀/词条文本」合并装备分类，避免刷屏。"""
        norm_kws = normalize_keywords(keywords)
        results = []
        for m in self.mods:
            text = m["text"]
            searchable = f"{text} {m['name']} {' '.join(m['mod_family'])} {' '.join(m['tags'])}"
            if norm_kws and not all(kw in searchable for kw in norm_kws):
                continue
            if exclude_keywords and any(kw in text for kw in exclude_keywords):
                continue
            if category and category not in m["category"]:
                continue
            if category_group and category_group != m["category_group"]:
                continue
            if source and source not in m["source"]:
                continue
            if affix_type and affix_type != m["affix_type"]:
                continue
            if tag and tag not in m["tags"]:
                continue
            if mod_family and not any(mod_family.lower() in f.lower() for f in m["mod_family"]):
                continue
            if max_ilvl is not None and isinstance(m["level"], int) and m["level"] > max_ilvl:
                continue
            if min_number is not None and self._max_number(text) < min_number:
                continue
            results.append(m)

        # 按 (source, affix_type, name, level, text, weight, mod_family) 聚合装备分类
        grouped = defaultdict(list)
        for m in results:
            key = (
                m["source"],
                m["affix_type"],
                m["name"] or "-",
                m["level"],
                m["text"],
                m["weight"],
                "/".join(m["mod_family"]),
            )
            grouped[key].append(m["category"])

        items = []
        for (src, at, name, lv, txt, w, fam), cats in sorted(
            grouped.items(), key=lambda x: (x[0][0], x[0][1], x[0][3] if isinstance(x[0][3], int) else 0, x[0][4])
        ):
            items.append({
                "source": src,
                "affix_type": at,
                "name": name,
                "level": lv,
                "text": txt,
                "weight": w,
                "mod_family": fam,
                "categories": sorted(set(cats)),
            })

        return {
            "matched_raw_rows": len(results),
            "grouped_count": len(items),
            "truncated": len(items) > limit,
            "items": items[:limit],
        }

    def calc_mod_probability(
        self,
        category: str,
        item_level: int,
        affix_type: str = "前缀",
        source: str = "基础",
        target_keywords: list[str] | None = None,
        existing_families: list[str] | None = None,
    ) -> dict:
        """
        计算指定装备、物品等级、词缀池下，目标词缀的精确出现概率。
        自动处理规则：
        - 渎灵词缀与异界的合并在同一权重池
        - 排除已有词缀族（互斥）
        - 过滤物品等级 > item_level 的词缀
        """
        if category not in self.categories:
            fuzzy = [c for c in self.categories if category in c]
            return {
                "error": f"未找到精确分类 '{category}'",
                "suggestions": fuzzy[:10],
            }

        # 渎灵词缀与异界的合并计算权重
        if source in ("渎灵词缀", "异界的"):
            valid_sources = {"渎灵词缀", "异界的"}
        else:
            valid_sources = {source}

        existing = set(existing_families or [])
        pool = []
        for m in self.mods:
            if m["category"] != category:
                continue
            if m["source"] not in valid_sources:
                continue
            if m["affix_type"] != affix_type:
                continue
            if isinstance(m["level"], int) and m["level"] > item_level:
                continue
            if existing and any(f in existing for f in m["mod_family"]):
                continue
            w = m["weight"]
            if not isinstance(w, (int, float)) or w <= 0:
                continue
            pool.append(m)

        total_weight = sum(m["weight"] for m in pool)
        if total_weight == 0:
            return {
                "category": category,
                "item_level": item_level,
                "sources_used": sorted(valid_sources),
                "affix_type": affix_type,
                "total_weight": 0,
                "pool_size": 0,
                "message": "该条件下没有可随机生成的词缀（权重总和为 0）",
            }

        targets = pool
        if target_keywords:
            targets = [
                m for m in pool
                if all(kw in f"{m['text']} {m['name']} {' '.join(m['mod_family'])}" for kw in target_keywords)
            ]

        target_weight = sum(m["weight"] for m in targets)
        return {
            "category": category,
            "item_level": item_level,
            "sources_used": sorted(valid_sources),
            "affix_type": affix_type,
            "excluded_families": sorted(existing),
            "pool_mod_count": len(pool),
            "total_weight": total_weight,
            "target_mod_count": len(targets),
            "target_weight": target_weight,
            "combined_probability_pct": round(target_weight / total_weight * 100, 4),
            "targets": [
                {
                    "source": m["source"],
                    "name": m["name"] or "-",
                    "level": m["level"],
                    "text": m["text"],
                    "mod_family": m["mod_family"],
                    "weight": m["weight"],
                    "probability_pct": round(m["weight"] / total_weight * 100, 4),
                }
                for m in targets[:30]
            ],
        }
