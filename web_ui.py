#!/usr/bin/env python3
"""PoE2 离线图鉴与天赋规划器。运行 python web_ui.py 启动本地服务。"""
from __future__ import annotations
import gzip
import json
import mimetypes
import os
import socket
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from database import DATA_PATH, ModDatabase

ROOT = Path(__file__).resolve().parent
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip().lstrip("vV")
HTML_PATH = ROOT / "web_ui.html"
UNIQUE_IMG_DIR = ROOT / "output" / "uniques" / "images"
SKILL_ICON_DIR = ROOT / "output" / "skills" / "icons"
ASC_IMG_DIR = ROOT / "output" / "ascendancies" / "images"
EMO_IMG_DIR = ROOT / "output" / "liquid_emotions" / "images"
PASSIVE_ATLAS_PATH = ROOT / "output" / "passive_tree" / "poe2_passive_atlas.json"
PASSIVE_ASSET_DIR = ROOT / "output" / "passive_tree" / "assets"
BASE_IMG_DIR = ROOT / "output" / "bases" / "images"
CRAFTING_IMG_DIR = ROOT / "output" / "crafting" / "images"

DB = ModDatabase(DATA_PATH)

# 天赋规划器：节点图只在第一次请求时构建一次（5,000+ 节点，逐请求重建太浪费）
PASSIVE_SKIP_TYPES = {"专精"}  # 专精节点没有独立图标且不可穿行，规划器不画
PASSIVE_PAYLOAD: dict | None = None
PASSIVE_PAYLOAD_LOCK = threading.Lock()


def _load_passive_atlas() -> dict:
    try:
        return json.loads(PASSIVE_ATLAS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": "", "images": {}, "icons": [], "index": {}, "frames": {}}


PASSIVE_ATLAS = _load_passive_atlas()


def get_passive_payload() -> dict:
    """把离线天赋图压成前端直接可用的一份载荷（节点/边/职业组/点数/圆心/图集索引）。"""
    global PASSIVE_PAYLOAD
    if PASSIVE_PAYLOAD is not None:
        return PASSIVE_PAYLOAD
    with PASSIVE_PAYLOAD_LOCK:
        if PASSIVE_PAYLOAD is not None:
            return PASSIVE_PAYLOAD

        nodes_out: dict[str, dict] = {}
        for nid, n in DB.passive_nodes.items():
            if n.get("is_dnt") or n.get("node_type") in PASSIVE_SKIP_TYPES:
                continue
            if n.get("x") == 0.0 and n.get("y") == 0.0 and not n.get("neighbors"):
                continue
            item = {
                "id": nid,
                "n": n.get("name", ""),
                "t": n.get("node_type", "小天赋"),
                "s": n.get("stats") or [],
                "x": n.get("x", 0.0),
                "y": n.get("y", 0.0),
                "i": n.get("icon_index", -1),
                "g": n.get("group", ""),
                "o": n.get("orbit", 0),
                "oi": n.get("orbit_index", 0),
            }
            asc = n.get("ascendancy") or ""
            if asc:
                item["asc"] = asc
            if n.get("is_notable"):
                item["nb"] = 1
            if n.get("is_keystone"):
                item["kb"] = 1
            if n.get("is_jewel_socket"):
                item["jb"] = 1
            if n.get("is_blighted"):
                item["bl"] = 1
            flavour = n.get("flavour_text") or []
            if flavour:
                item["f"] = flavour
            node_name = n.get("name", "")
            anoint = DB.anoints_by_name.get(node_name)
            if not anoint and "(" in node_name and node_name.endswith(")"):
                cn_part = node_name.rsplit("(", 1)[-1][:-1].strip()
                anoint = DB.anoints_by_name.get(cn_part)
            if anoint:
                item["a"] = anoint["recipe_str"]
            nodes_out[nid] = item

        edges_out = []
        seen_edges = set()
        for nid in nodes_out:
            for nb in (DB.passive_nodes[nid].get("neighbors") or []):
                if nb in nodes_out:
                    pair = (nid, nb) if nid < nb else (nb, nid)
                    if pair not in seen_edges:
                        seen_edges.add(pair)
                        edges_out.append([pair[0], pair[1]])

        # 零邻居节点分两种：
        #   1) 涂油专属（isBlighted，DeliriumAnoint_*）：保留并标 sp，前端单独渲染、可标记涂油
        #   2) 只剩 [DNT] 邻居的废弃升华桩（名字是 AscendancyTemplar1Small2 这种）：直接隐藏
        degree = {nid: 0 for nid in nodes_out}
        for a, b in edges_out:
            degree[a] += 1
            degree[b] += 1
        for nid, deg in list(degree.items()):
            if deg != 0:
                continue
            if nodes_out[nid].get("bl"):
                nodes_out[nid]["sp"] = 1
            else:
                nodes_out.pop(nid, None)

        PASSIVE_PAYLOAD = {
            "nodes": nodes_out,
            "edges": edges_out,
            "meta": DB.passive_meta,
            "class_starts": DB.passive_class_starts,
            "class_groups": DB.passive_class_groups,
            "ascendancy_starts": DB.passive_ascendancy_starts,
            "points": DB.passive_points,
            "constants": DB.passive_constants,
            "group_centers": DB.passive_group_centers,
            "atlas": {
                "version": PASSIVE_ATLAS.get("version", ""),
                "images": PASSIVE_ATLAS.get("images", {}),
                "icon_count": len(PASSIVE_ATLAS.get("icons") or []),
            },
        }
        return PASSIVE_PAYLOAD


COMPRESS_MIN_BYTES = 1024  # 小于这个体量的响应压了也省不了几个字节，反而多耗 CPU


def _accepts_gzip(accept_encoding: str) -> bool:
    """解析 Accept-Encoding，正确处理 q=0（明确拒绝）与通配符 *。"""
    for part in (accept_encoding or "").split(","):
        token, _, params = part.strip().partition(";")
        if token.strip().lower() not in ("gzip", "*"):
            continue
        quality = 1.0
        for param in params.split(";"):
            key, _, value = param.partition("=")
            if key.strip().lower() != "q":
                continue
            try:
                quality = float(value)
            except ValueError:
                quality = 0.0
        if quality > 0:
            return True
    return False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write(f"[WebUI] {self.address_string()} - {fmt % args}\n")

    def _send_body(
        self,
        body: bytes,
        content_type: str,
        status: int = 200,
    ):
        """统一出口：按客户端能力选择 gzip，并保证 Content-Length 与实际字节数一致。"""
        if len(body) >= COMPRESS_MIN_BYTES and _accepts_gzip(self.headers.get("Accept-Encoding", "")):
            body = gzip.compress(body, compresslevel=6)
            compressed = True
        else:
            compressed = False
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        # 本地图鉴数据更新频繁，禁止浏览器启发式缓存，避免刷新后仍读到旧数据
        self.send_header("Cache-Control", "no-store, must-revalidate")
        if compressed:
            self.send_header("Content-Encoding", "gzip")
        # 同一 URL 可能返回压缩或未压缩两种表示，必须声明，避免被缓存串味
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, obj: dict, status: int = 200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_body(body, "application/json; charset=utf-8", status)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send_body(HTML_PATH.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/api/config":
            self._send_json({
                "version": VERSION,
                "stats": {
                    "total_records": len(DB.mods),
                    "category_count": len(DB.categories),
                    "categories": DB.categories,
                    "sources": DB.sources,
                    "unique_count": len(DB.uniques),
                    "unique_tabs": DB.unique_tabs,
                    "unique_classes": DB.unique_classes,
                    "unique_custom_tags": DB.all_custom_unique_tags(),
                    "skill_count": len(DB.skills),
                    "keyword_count": len(DB.keywords),
                    "passive_count": len(DB.passive_valid_list),
                    "anoint_count": len(DB.anoints),
                    "base_count": len(DB.bases),
                    "base_groups": DB.base_groups,
                    "base_categories": DB.base_categories,
                    "vaal_enchant_count": len(DB.vaal_enchants),
                    "crafting_count": len(DB.crafting),
                },
            })
        elif self.path.split("?", 1)[0] == "/api/hover_data":
            # 首屏只需要关键词（~0.5MB）；全量技能悬浮数据（~4MB）对当前 UI 无用，
            # 改为按需拉取：?scope=keywords|skills|all，或 ?scope=skill&slug=xxx 取单个。
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            scope = (query.get("scope", ["keywords"])[0] or "keywords").strip().lower()
            payload: dict = {}

            if scope in ("keywords", "all"):
                payload["keywords"] = {
                    alias: {"name": kw["name"], "description": kw["description"]}
                    for alias, kw in DB.keywords_by_alias.items()
                }
            if scope in ("skills", "all"):
                skills_map = {}
                for s in DB.skills:
                    icon_f = s.get("icon_file") or ""
                    item = dict(s)
                    item["icon_web_path"] = f"/skill-icons/{Path(icon_f).name}" if icon_f else ""
                    skills_map[s["slug"]] = item
                payload["skills"] = skills_map
            if scope == "skill":
                slug = (query.get("slug", [""])[0] or "").strip()
                skill = DB.skills_by_slug.get(slug)
                if not skill:
                    self._send_json({"error": f"未找到技能: {slug}"}, 404)
                    return
                icon_f = skill.get("icon_file") or ""
                item = dict(skill)
                item["icon_web_path"] = f"/skill-icons/{Path(icon_f).name}" if icon_f else ""
                payload["skill"] = item

            self._send_json(payload)
        elif self.path == "/api/crafting":
            items = []
            for c in DB.crafting:
                obj = dict(c)
                img_f = c.get("image_file") or ""
                if img_f and (CRAFTING_IMG_DIR / Path(img_f).name).exists():
                    obj["icon_web_path"] = f"/crafting-images/{Path(img_f).name}"
                else:
                    obj["icon_web_path"] = c.get("image_url") or ""
                items.append(obj)
            self._send_json({"total": len(items), "categories": DB.crafting_categories, "items": items})
        elif self.path.startswith("/crafting-images/"):
            fname = Path(urllib.parse.unquote(self.path[len("/crafting-images/"):])).name
            img_path = CRAFTING_IMG_DIR / fname
            if not img_path.exists() or not img_path.is_file():
                self.send_error(404)
                return
            data = img_path.read_bytes()
            ctype, _ = mimetypes.guess_type(str(img_path))
            self.send_response(200)
            self.send_header("Content-Type", ctype or "image/webp")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path == "/api/anoints":
            emos = []
            for e in DB.emotions:
                obj = dict(e)
                obj["icon_web_path"] = f"/emotion-images/{Path(e['icon_file']).name}" if e.get("icon_file") else ""
                emos.append(obj)
            self._send_json({"emotions": emos, "anoints": DB.anoints})
        elif self.path.startswith("/emotion-images/"):
            fname = Path(urllib.parse.unquote(self.path[len("/emotion-images/"):])).name
            img_path = EMO_IMG_DIR / fname
            if not img_path.exists() or not img_path.is_file():
                self.send_error(404)
                return
            data = img_path.read_bytes()
            ctype, _ = mimetypes.guess_type(str(img_path))
            self.send_response(200)
            self.send_header("Content-Type", ctype or "image/webp")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path == "/api/ascendancies":
            items = []
            for a in DB.ascendancies:
                obj = dict(a)
                obj["icon_web_path"] = f"/ascendancy-images/{Path(a['icon_file']).name}" if a.get("icon_file") else ""
                obj["base_icon_web_path"] = f"/ascendancy-images/{Path(a['base_icon_file']).name}" if a.get("base_icon_file") else ""
                obj["art_web_path"] = f"/ascendancy-images/{Path(a['art_file']).name}" if a.get("art_file") else ""
                items.append(obj)
            self._send_json({"total": len(items), "items": items})
        elif self.path.startswith("/ascendancy-images/"):
            fname = Path(urllib.parse.unquote(self.path[len("/ascendancy-images/"):])).name
            img_path = ASC_IMG_DIR / fname
            if not img_path.exists() or not img_path.is_file():
                self.send_error(404)
                return
            data = img_path.read_bytes()
            ctype, _ = mimetypes.guess_type(str(img_path))
            self.send_response(200)
            self.send_header("Content-Type", ctype or "image/webp")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path == "/api/passive_graph":
            self._send_json(get_passive_payload())
        elif self.path == "/api/passive_atlas":
            # 图标/边框图集索引（Art 路径 → webp 裁切矩形），节流后与图一起进浏览器缓存
            self._send_json(PASSIVE_ATLAS)
        elif self.path.startswith("/passive-assets/"):
            fname = Path(urllib.parse.unquote(self.path[len("/passive-assets/"):])).name
            asset_path = PASSIVE_ASSET_DIR / fname
            if not asset_path.exists() or not asset_path.is_file():
                self.send_error(404)
                return
            data = asset_path.read_bytes()
            ctype, _ = mimetypes.guess_type(str(asset_path))
            self.send_response(200)
            self.send_header("Content-Type", ctype or "image/webp")
            self.send_header("Cache-Control", "public, max-age=604800")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path.startswith("/api/unique/"):
            slug = urllib.parse.unquote(self.path[len("/api/unique/"):]).strip("/")
            item = DB.get_unique_by_slug(slug)
            if not item:
                self._send_json({"error": f"未找到暗金: {slug}"}, 404)
            else:
                self._send_json(item)
        elif self.path.startswith("/api/skill/"):
            slug = urllib.parse.unquote(self.path[len("/api/skill/"):]).strip("/")
            item = DB.get_skill_detail(slug)
            if not item:
                self._send_json({"error": f"未找到技能: {slug}"}, 404)
            else:
                self._send_json(item)
        elif self.path.startswith("/unique-images/"):
            fname = Path(urllib.parse.unquote(self.path[len("/unique-images/"):])).name
            img_path = UNIQUE_IMG_DIR / fname
            if not img_path.exists() or not img_path.is_file():
                self.send_error(404)
                return
            data = img_path.read_bytes()
            ctype, _ = mimetypes.guess_type(str(img_path))
            self.send_response(200)
            self.send_header("Content-Type", ctype or "image/webp")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path.startswith("/assets/"):
            fname = Path(urllib.parse.unquote(self.path[len("/assets/"):])).name
            img_path = ROOT / "assets" / fname
            if not img_path.exists() or not img_path.is_file():
                self.send_error(404)
                return
            data = img_path.read_bytes()
            ctype, _ = mimetypes.guess_type(str(img_path))
            self.send_response(200)
            self.send_header("Content-Type", ctype or "application/octet-stream")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path.startswith("/base-images/"):
            fname = Path(urllib.parse.unquote(self.path[len("/base-images/"):])).name
            img_path = BASE_IMG_DIR / fname
            if not img_path.exists() or not img_path.is_file():
                self.send_error(404)
                return
            data = img_path.read_bytes()
            ctype, _ = mimetypes.guess_type(str(img_path))
            self.send_response(200)
            self.send_header("Content-Type", ctype or "image/webp")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path.startswith("/skill-icons/"):
            fname = Path(urllib.parse.unquote(self.path[len("/skill-icons/"):])).name
            img_path = SKILL_ICON_DIR / fname
            if not img_path.exists() or not img_path.is_file():
                self.send_error(404)
                return
            data = img_path.read_bytes()
            ctype, _ = mimetypes.guess_type(str(img_path))
            self.send_response(200)
            self.send_header("Content-Type", ctype or "image/webp")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_error(404)

    def do_POST(self):
        try:
            body = self._read_json()
        except Exception as e:
            self._send_json({"error": f"请求体解析失败: {e}"}, 400)
            return

        if self.path == "/api/search":
            try:
                kw_str = (body.get("keywords") or "").strip()
                keywords = [k for k in kw_str.split() if k] if kw_str else None
                min_num = body.get("min_number")
                min_num = float(min_num) if min_num not in (None, "") else None
                max_ilvl = body.get("max_ilvl")
                max_ilvl = int(max_ilvl) if max_ilvl not in (None, "") else None
                res = DB.search_mods(
                    keywords=keywords,
                    category=(body.get("category") or "").strip() or None,
                    source=(body.get("source") or "").strip() or None,
                    affix_type=(body.get("affix_type") or "").strip() or None,
                    max_ilvl=max_ilvl,
                    min_number=min_num,
                    limit=100,
                )
                self._send_json(res)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)

        elif self.path == "/api/search_uniques":
            try:
                kw_str = (body.get("keywords") or "").strip()
                keywords = [k for k in kw_str.split() if k] if kw_str else None
                res = DB.search_uniques(
                    keywords=keywords,
                    item_class=(body.get("item_class") or "").strip() or None,
                    tab=(body.get("tab") or "").strip() or None,
                    custom_tag=(body.get("custom_tag") or "").strip() or None,
                    only_cultivated=bool(body.get("only_cultivated")),
                    limit=60,
                )
                self._send_json(res)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)

        elif self.path == "/api/passive_path":
            try:
                start = (body.get("start") or "").strip()
                targets = body.get("targets") or []
                if not start or not isinstance(targets, list) or not targets:
                    self._send_json({"error": "需要提供起点 start 和至少一个目标 targets"}, 400)
                    return
                self._send_json(DB.shortest_passive_path(start, targets))
            except Exception as e:
                self._send_json({"error": str(e)}, 500)

        elif self.path == "/api/search_skills":
            try:
                kw_str = (body.get("keywords") or "").strip()
                keywords = [k for k in kw_str.split() if k] if kw_str else None
                res = DB.search_skills(
                    keywords=keywords,
                    category=(body.get("category") or "").strip() or None,
                    gem_color=(body.get("gem_color") or "").strip() or None,
                    tags=body.get("tags") or None,
                    compact=True,
                    limit=0,  # 技能页一次铺完整个库，不再只给前 80 个
                )
                # 标签词表与出现次数保持全库口径，选中标签后筛选条不会跟着塌掉
                res["facets"] = DB.skill_facets
                self._send_json(res)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)

        elif self.path == "/api/search_bases":
            try:
                kw_str = (body.get("keywords") or "").strip()
                keywords = [k for k in kw_str.split() if k] if kw_str else None
                res = DB.search_bases(
                    keywords=keywords,
                    group=(body.get("group") or "").strip() or None,
                    category=(body.get("category") or "").strip() or None,
                    has_implicit=bool(body.get("has_implicit")),
                    sort_by=(body.get("sort_by") or "req_level").strip(),
                    limit=120,
                )
                for it in res.get("items", []):
                    img_f = it.get("image_file") or ""
                    if img_f and (BASE_IMG_DIR / Path(img_f).name).exists():
                        it["image_web_path"] = f"/base-images/{Path(img_f).name}"
                    else:
                        it["image_web_path"] = it.get("image_url") or ""
                self._send_json(res)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)

        elif self.path == "/api/search_vaal_enchants":
            try:
                kw_str = (body.get("keywords") or "").strip()
                keywords = [k for k in kw_str.split() if k] if kw_str else None
                res = DB.search_vaal_enchants(
                    category=(body.get("category") or "").strip() or None,
                    group=(body.get("group") or "").strip() or None,
                    keywords=keywords,
                    limit=120,
                )
                self._send_json(res)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)

        elif self.path == "/api/unique_tags":
            try:
                slug = (body.get("slug") or "").strip()
                tags = body.get("tags")
                if not slug or not isinstance(tags, list):
                    self._send_json({"error": "需要提供 slug 和 tags 列表"}, 400)
                    return
                saved = DB.set_unique_tags(slug, tags)
                self._send_json({
                    "slug": slug,
                    "tags": saved,
                    "all_tags": DB.all_custom_unique_tags(),
                })
            except Exception as e:
                self._send_json({"error": str(e)}, 500)

        else:
            self.send_error(404)


def _is_port_in_use(port: int, host: str = "127.0.0.1", timeout: float = 0.2) -> bool:
    """端口上是否已有进程在监听。

    Windows 上 http.server 默认带 SO_REUSEADDR，两个实例可以"绑同一端口"而不报错，
    结果是后启动的静默抢占、先启动的收不到请求。所以绑定前先做一次 TCP 探测，
    让回退行为确定：真有人占着就跳过，不靠 bind 抛不抛异常。
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(timeout)
        return probe.connect_ex((host, port)) == 0


def create_http_server(
    preferred_port: int,
    host: str = "127.0.0.1",
    max_attempts: int = 20,
) -> tuple[ThreadingHTTPServer, int]:
    """
    在 preferred_port 上创建 HTTP 服务；端口被占用或处于系统保留区间时自动顺延。

    Windows 上端口被别的进程占用往往报 WinError 10013（PermissionError）而不是
    10048，看起来像权限问题，实际只是端口不可用。这里统一按 OSError 处理并顺延，
    避免用户双击启动脚本后拿到一段 traceback。
    """
    last_error: OSError | None = None
    tried = 0
    for port in range(preferred_port, min(preferred_port + max_attempts, 65536)):
        tried += 1
        # preferred_port=0 交给系统分配，不需要探测
        if port != 0 and _is_port_in_use(port, host):
            print(f"[端口] {port} 已被其他进程监听，尝试下一个…")
            continue
        try:
            server = ThreadingHTTPServer((host, port), Handler)
            # preferred_port=0 时由系统分配端口，必须回传真实端口，否则浏览器会打开错地址
            return server, server.server_address[1]
        except OSError as e:
            last_error = e
            reason = getattr(e, "strerror", "") or str(e)
            print(f"[端口] {port} 不可用（{reason}），尝试下一个…")
    raise RuntimeError(
        f"连续 {tried} 个端口（{preferred_port}–{preferred_port + tried - 1}）都无法绑定：{last_error}"
    )


def main() -> int:
    import webbrowser

    preferred_port = int(os.environ.get("PORT", "8765"))
    try:
        server, port = create_http_server(preferred_port)
    except RuntimeError as e:
        print(f"[错误] {e}")
        print("提示：可换一个端口启动，例如 PORT=9000 python web_ui.py")
        return 1

    url = f"http://127.0.0.1:{port}"
    if port != preferred_port:
        print(f"[提示] 端口 {preferred_port} 已被占用，本次改用 {port}（可用 PORT 环境变量指定端口）。")
    print(f"P2F · PoE2 Foundry 已启动：{url}")
    print(f"已加载 {len(DB.mods)} 条词缀、{len(DB.uniques)} 件暗金、{len(DB.skills)} 颗技能宝石。按 Ctrl+C 退出。")

    no_browser = ("--no-browser" in sys.argv) or (os.environ.get("NO_BROWSER", "").strip() in ("1", "true", "True"))
    if not no_browser:
        def _open():
            time.sleep(0.6)
            try:
                webbrowser.open(url)
            except Exception:
                pass
        threading.Thread(target=_open, daemon=True).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止服务。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
