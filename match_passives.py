r"""只读天赋图截图匹配。原图左上角为 (0, 0)，标定点格式为 节点ID X Y。

python match_passives.py screenshot.png --center "勇氣與榮耀"
python match_passives.py assets/screenshots/tutorial/11-tree-bfs.jpg \
    --anchor 54447 953 1987 --anchor 45918 135 903 --anchor 57513 1516 713

需要 Pillow。只报告有高亮连线证据的候选，不补最短路，不写入构筑。
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import mean

from scrape_poe2db_tree import clean_stat

GRAPH = Path(__file__).resolve().parent / "output/passive_tree/poe2_passive_graph.json"
# 同一档客户端缩放下的两次测量约为 0.144025 和 0.144046 像素/图坐标单位。
GAME_SIZE = (2560, 1440)
GAME_SCALE = 0.144036
# 该分辨率下固定的标题、搜索栏、药剂栏、技能栏和底部经验条。
GAME_OVERLAYS = ((850, 0, 1710, 72), (2230, 0, 2560, 355),
                 (0, 1240, 665, 1440), (1890, 1240, 2560, 1440),
                 (0, 1418, 2560, 1440))


def calibrate(nodes, anchors, *, fixed_center=False, fixed_scale=None):
    """最小二乘拟合等比缩放和平移。旋转、拉伸或版本不符时保留残差。"""
    if not anchors or (len(anchors) == 1 and fixed_scale is None):
        raise ValueError("请指定 --center，或用至少两个 --anchor 标定缩放")
    if len({i for i, _, _ in anchors}) != len(anchors):
        raise ValueError("标定节点不能重复")
    # 用复数表示二维坐标，实部是 x，虚部是 y。只拟合一个正实数比例。
    samples = []
    for i, x, y in anchors:
        if i not in nodes:
            raise ValueError(f"找不到标定节点 {i}")
        samples.append((complex(nodes[i]["x"], nodes[i]["y"]), complex(float(x), float(y))))
    if fixed_center:
        a, b = samples[0]
    else:
        a, b = (sum(col) / len(samples) for col in zip(*samples))
    scale = fixed_scale
    if scale is None:
        variance = sum(abs(u - a) ** 2 for u, v in samples)
        if not variance:
            raise ValueError("标定节点重合")
        scale = sum(((u - a).conjugate() * (v - b)).real for u, v in samples) / variance
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("缩放无效，请检查节点 ID 和像素坐标")
    offset = b - scale * a
    errors = [abs(scale * u + offset - v) for u, v in samples]
    return scale, offset, errors


def edge_curve(a, b, center=None):
    """同一轨道用短弧，其他连线用直线。"""
    if center is not None:
        v, w = a - center, b - center
        if abs(v) > 2 and abs(abs(v) - abs(w)) < max(1, abs(v) * 0.02):
            q = w / v
            angle = math.atan2(q.imag, q.real)
            return lambda t: center + v * complex(math.cos(angle * t), math.sin(angle * t))
    return lambda t: a + (b - a) * t


def raw_tree(graph):
    meta = json.loads(GRAPH.with_name("raw_tree_cn.meta.json").read_text(encoding="utf-8"))
    if (graph["meta"].get("source_type") != "poe2db"
            or meta["version"] != graph["meta"]["data_version"]):
        raise ValueError("原始天赋树与当前图的来源或版本不一致")
    return json.loads(GRAPH.with_name("raw_tree_cn.json").read_text(encoding="utf-8"))


def local_overrides(graph):
    path = GRAPH.with_name(f"raw_tree_tw_{graph['meta']['data_version']}.json")
    return json.loads(path.read_text(encoding="utf-8"))["skillOverrides"] if path.exists() else {}


def normalize_name(text):
    return text.strip().casefold().replace("與", "和").replace("与", "和")


def infer_class(raw, tw, ref):
    """只有唯一职业使用该替换名或替换 ID 时才推断职业。位置 ID 由多个职业共享。"""
    token = normalize_name(ref)
    if ref in raw["nodes"] or not token:
        return None
    matches = set()
    for cls in raw["classes"]:
        for override in (cls.get("overridePairs") or {}).values():
            key = str(override)
            skill = raw["skillOverrides"].get(key)
            if not skill:
                continue
            local = tw.get(key)
            names = [skill["name"]]
            if local and local["id"] == skill["id"]:
                names.append(local["name"])
            if ref == key or token in map(normalize_name, names):
                matches.add(cls["name"])
    return next(iter(matches)) if len(matches) == 1 else None


def class_nodes(graph, raw, class_name, tw=None):
    """位置与连线保留原 ID，按职业替换显示名和词条，不修改共用底图。"""
    cls = next((c for c in raw["classes"] if c["name"].casefold() == class_name.casefold()), None)
    if cls is None:
        raise ValueError(f"未找到职业 {class_name}，请用英文基础职业名，例如 Duelist")
    if tw is None:
        tw = local_overrides(graph)
    nodes = graph["nodes"].copy()
    for i, override in (cls.get("overridePairs") or {}).items():
        if i not in nodes:
            continue
        key = str(override)
        skill = raw["skillOverrides"].get(key)
        if not skill:
            raise ValueError(f"职业节点 {i} 缺少替换词条 {key}")
        local = tw.get(key)
        name = skill["name"]
        if local and local["id"] == skill["id"]:
            name += f"({local['name']})"
        else:
            local = skill
        nodes[i] = dict(nodes[i], override_id=key, name=name,
                        stats=[clean_stat(s) for s in local["stats"]])
    return nodes


def center_id(nodes, ref):
    """在已套用职业词条的节点中解析唯一的中心位置。"""
    if ref in nodes:
        return ref

    token = normalize_name(ref)
    if not token:
        raise ValueError("中心天赋不能为空")
    found = []
    for i, n in nodes.items():
        en, _, local = n["name"].partition("(")
        if ref == n.get("override_id") or token in (normalize_name(en), normalize_name(local.rstrip(")"))):
            found.append(i)
    if len(found) != 1:
        raise ValueError(f"中心天赋 {ref} 匹配到 {len(found)} 个位置，请检查职业或使用节点 ID")
    return found[0]


def game_arc_centers(graph, raw=None):
    """客户端连线可以跨组。读取原始连接的圆心，保留规划器原有的画法。"""
    if raw is None:
        raw = raw_tree(graph)
    centers = {}
    for i, node in raw["nodes"].items():
        for link in node.get("connections") or []:
            if link.get("orbit") and "orbitX" in link and "orbitY" in link:
                pair = tuple(sorted((i, str(link["to"]))))
                centers[pair] = complex(link["orbitX"], link["orbitY"])
    return centers


def lit_frame(pixels, bounds, p, node, scale, min_red):
    """检查金色外圈，避免把界面文字、升华背景和技能特效当作亮线。"""
    left, top, right, bottom = bounds
    size = 93 if node.get("is_keystone") else 67 if node.get("is_notable") else 45
    radius = scale * size

    def lit(q):
        x, y = round(q.real), round(q.imag)
        if not (left <= x < right and top <= y < bottom):
            return False
        r, g, b = pixels[x, y]
        return r >= min_red and r >= g >= r * 0.53 and r - b > 30

    count = 0
    for j in range(36):
        angle = math.tau * j / 36
        direction = complex(math.cos(angle), math.sin(angle))
        if any(lit(p + direction * (radius + d)) for d in (-1, 0, 1)):
            count += 1
    return count >= 6


def edge_score(pixels, bounds, curve, radius, min_red, *, game=False):
    # 只检测连线中段，避开端点的金色边框。比较两侧背景，排除大块亮色。
    left, top, right, bottom = bounds

    def gold(p):
        x, y = round(p.real), round(p.imag)
        if not (left <= x < right and top <= y < bottom):
            return False
        r, g, b = pixels[x, y]
        if game and min(r, g) >= max(215, min_red, b - 2):
            return True  # 客户端亮线中心接近白色，可能叠加绿色特效
        return r >= min_red and r >= g >= 0.55 * r and g - b >= 15 and r - b >= 40

    def sample(t):
        p = curve(t)
        direction = curve(t + 0.01) - curve(t - 0.01)
        normal = 1j * direction / (abs(direction) or 1)
        return any(gold(p + k * normal) for k in range(-radius, radius + 1)) and not (
            gold(p + 3 * radius * normal) and gold(p - 3 * radius * normal)
        )

    return mean(sample(0.25 + i / 20) for i in range(11))


def components(edges, nodes):
    adjacency = {}
    for a, b, _ in edges:
        adjacency.setdefault(a, set()).add(b)
        adjacency.setdefault(b, set()).add(a)
    result = []
    while adjacency:
        first = next(iter(adjacency))
        group, stack = set(), [first]
        while stack:
            i = stack.pop()
            if i not in group:
                group.add(i)
                stack.extend(adjacency.pop(i))
        starts = sorted(i for i in group if nodes[i]["node_type"] in ("职业起点", "升华起点"))
        result.append({"starts": starts, "ids": sorted(group)})
    return sorted(result, key=lambda c: -len(c["ids"]))


def match(graph, image, anchors=(), *, bounds=None, probes=(), min_red=135, threshold=0.8,
          game=False, class_name=None, center_node=None):
    """按原图坐标查询节点，并把只有一个可见起点的高亮路线与待核实片段分开。"""
    if not 0 < threshold <= 1 or not 0 <= min_red <= 255:
        raise ValueError("覆盖率应在 (0, 1]，颜色下限应在 [0, 255]")
    if center_node is not None and not anchors:
        game = True
    infer = game and center_node is not None and not class_name
    raw = raw_tree(graph) if class_name or infer else None
    tw = local_overrides(graph) if infer else None
    if infer:
        class_name = infer_class(raw, tw, center_node)
    source = class_nodes(graph, raw, class_name, tw) if class_name else graph["nodes"]
    nodes = {i: n for i, n in source.items()
             if not n.get("is_dnt") and n["node_type"] != "专精"}
    if center_node is not None:
        # 像素索引从 0 开始，偶数宽高的几何中心在四个像素之间。
        center_node = center_id(nodes, center_node)
        anchors = [(center_node, (image.width - 1) / 2, (image.height - 1) / 2), *anchors]
    preset = game and len(anchors) == 1
    scale, offset, errors = calibrate(nodes, anchors, fixed_center=center_node is not None,
                                      fixed_scale=GAME_SCALE if preset else None)
    overlays = GAME_OVERLAYS if preset and image.size == GAME_SIZE and bounds is None else ()
    left, top, right, bottom = bounds or (0, 0, image.width, image.height)
    if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
        raise ValueError("截图范围无效")
    for _, x, y in anchors:
        if not (left <= float(x) < right and top <= float(y) < bottom):
            raise ValueError("标定点在截图范围之外")
    radius = max(2, round(scale * 35))
    if max(errors) > radius * 1.5:
        raise ValueError(f"标定残差过大（{max(errors):.1f} 像素），请核对标定点或天赋树版本")
    pos = {}
    for i, n in nodes.items():
        p = complex(n["x"], n["y"]) * scale + offset
        if left <= p.real < right and top <= p.imag < bottom:
            pos[i] = p

    def describe(i):
        return {"id": i, "name": nodes[i]["name"], "type": nodes[i]["node_type"],
                "override_id": nodes[i].get("override_id"), "stats": nodes[i].get("stats", []),
                "pixel": [round(pos[i].real, 1), round(pos[i].imag, 1)]}

    rgb = image.convert("RGB")
    pixels = rgb.load()
    bounds = (left, top, right, bottom)
    centers = game_arc_centers(graph, raw) if game else {}
    frames = {}

    def highlighted(i):
        if i not in frames:
            frames[i] = lit_frame(pixels, bounds, pos[i], nodes[i], scale, min_red)
        return frames[i]

    # 遮挡只排除连线判定，仍允许用 --probe 查询该处的底图坐标。
    visible = {i for i, p in pos.items()
               if not any(x1 <= p.real < x2 and y1 <= p.imag < y2 for x1, y1, x2, y2 in overlays)}
    hits = []
    for a, p in pos.items():
        if a not in visible:
            continue
        n = nodes[a]
        for b in n["neighbors"]:
            if b not in visible or a >= b or abs(p - pos[b]) < 5:
                continue
            m = nodes[b]
            if n.get("ascendancy") != m.get("ascendancy"):
                continue
            center = None
            if (a, b) in centers:
                center = centers[a, b] * scale + offset
            elif n["group"] == m["group"] and n["orbit"] == m["orbit"]:
                xy = graph["group_centers"].get(n["group"])
                if xy:
                    center = complex(*xy) * scale + offset
            score = edge_score(pixels, bounds, edge_curve(p, pos[b], center),
                               radius, min_red, game=game)
            if score >= threshold:
                if game and not all(highlighted(i) for i in (a, b)
                                    if nodes[i]["node_type"] not in ("职业起点", "升华起点")):
                    continue
                hits.append((a, b, round(score, 3)))

    # 升华面板会遮住主树起点的短线。仅在第一颗天赋本身已连到亮线时
    # 推断这一跳，单独记录，不能把它当成有像素证据的边。
    inferred = []
    if game:
        seen = {i for a, b, _ in hits for i in (a, b)}
        for start in pos:
            if start not in visible or nodes[start]["node_type"] != "职业起点" or start in seen:
                continue
            first = [i for i in nodes[start]["neighbors"] if i in seen and not nodes[i]["ascendancy"]]
            if len(first) == 1:
                inferred.append((start, first[0]))
    groups = components(hits + [(a, b, None) for a, b in inferred], nodes)
    # 缺少起点的局部截图也可以查看候选，但不能直接计入已点天赋。
    routes = [c for c in groups if len(c["starts"]) == 1]
    uncertain = [c for c in groups if len(c["starts"]) != 1]
    nearest = []
    for x, y in probes:
        if not (left <= x < right and top <= y < bottom):
            raise ValueError("查询点在截图范围之外")
        point = complex(x, y)

        def delta(i):
            return abs(pos[i] - point)

        nearest.append({"pixel": [x, y], "candidates": [
            dict(describe(i), distance=round(delta(i), 1))
            for i in sorted(pos, key=delta)[:3] if delta(i) <= radius * 3
        ]})
    return {
        "version": graph["meta"]["data_version"],
        "class_name": class_name,
        "class_inferred": bool(infer and class_name),
        "center_node": describe(center_node) if center_node is not None else None,
        "class_warning": None if class_name else "未指定基础职业，起点附近的名称和词条可能与角色不同。",
        "game": game,
        "inferred_start_links": inferred,
        "image_size": list(image.size),
        "bounds": [left, top, right, bottom],
        "anchors": [[i, float(x), float(y)] for i, x, y in anchors],
        "min_red": min_red, "threshold": threshold,
        "scale": scale, "offset": [offset.real, offset.imag],
        "scale_source": "fixed" if preset else "calibrated",
        "scale_warning": ("单点模式按 2560×1440 原图的缩放计算，无法独立验证比例。"
                          if preset else None),
        "excluded_overlays": list(overlays),
        "anchor_errors_px": [round(e, 2) for e in errors],
        "note": "只表示截图中疑似高亮的路径。预览、推荐、武器组、未拍到或被遮挡的部分需要核实。",
        "routes": routes,
        "candidates": [describe(i) for group in routes for i in group["ids"] if i not in group["starts"]],
        "review_groups": [[describe(i) for i in group["ids"]] for group in uncertain],
        "edges_with_coverage": hits,
        "probes": nearest,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("image", type=Path)
    parser.add_argument("--game", action="store_true", help="使用客户端弧线、亮线和节点金框判定")
    parser.add_argument("--class-name", help="英文基础职业名，例如 Duelist，按职业解析起点附近的天赋")
    parser.add_argument("--center", help="画面中心的天赋名或 ID。单独使用时自动采用 2560×1440 游戏预设")
    parser.add_argument("--anchor", nargs=3, action="append", default=[], metavar=("ID", "X", "Y"),
                        help="提供其他地标重新标定比例，或配合 --game 单点定位未居中的截图")
    parser.add_argument("--probe", nargs=2, action="append", type=float, default=[], help="查询像素附近的节点")
    parser.add_argument("--bounds", nargs=4, type=int, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"))
    parser.add_argument("--min-red", type=int, default=135, help="金色高亮的红通道下限")
    parser.add_argument("--threshold", type=float, default=0.8, help="连线中段最低高亮覆盖率")
    args = parser.parse_args()
    try:
        from PIL import Image
    except ImportError:
        parser.error("截图匹配需安装可选依赖 Pillow")
    try:
        graph = json.loads(GRAPH.read_text(encoding="utf-8"))
        with Image.open(args.image) as image:
            result = match(graph, image, args.anchor, bounds=args.bounds, probes=args.probe,
                           min_red=args.min_red, threshold=args.threshold, game=args.game,
                           class_name=args.class_name, center_node=args.center)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
