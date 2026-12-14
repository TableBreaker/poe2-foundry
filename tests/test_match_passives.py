"""标定和截图回归测试。没有 Pillow 时仍可运行几何测试。"""
import json
import unittest
from unittest.mock import patch

import match_passives as mp

try:
    from PIL import Image
except ImportError:
    Image = None


class GeometryTests(unittest.TestCase):
    def test_single_anchor_uses_fixed_scale(self):
        nodes = {"a": {"x": 431.178, "y": 2762.72}}
        scale, offset, errors = mp.calibrate(nodes, [("a", 1147.5, 519.5)], fixed_scale=mp.GAME_SCALE)
        self.assertEqual(scale, 0.144036)
        self.assertAlmostEqual(scale * complex(431.178, 2762.72) + offset, 1147.5 + 519.5j)
        self.assertAlmostEqual(errors[0], 0)
        for invalid in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                mp.calibrate(nodes, [("a", 100, 200)], fixed_scale=invalid)

    def test_ambiguous_class_not_inferred(self):
        raw = {"nodes": {"1": {}}, "skillOverrides": {"2": {"id": "shared", "name": "Damage"}},
               "classes": [{"name": name, "overridePairs": {"1": 2}} for name in ("A", "B")]}
        for ref in ("1", "2", "Damage", "Unknown"):
            self.assertIsNone(mp.infer_class(raw, {}, ref))

    def test_scale_and_crop(self):
        nodes = {"a": {"x": -100, "y": 300}, "b": {"x": 200, "y": 100}}
        scale, offset, errors = mp.calibrate(nodes, [("a", 10, 80), ("b", 70, 40)])
        self.assertAlmostEqual(scale, 0.2)
        self.assertAlmostEqual(offset, 30 + 20j)
        self.assertAlmostEqual(max(errors), 0)

    def test_bad_landmarks(self):
        nodes = {"a": {"x": 1, "y": 1}, "b": {"x": 2, "y": 1}}
        for anchors in [[("a", 1, 2)], [("a", 1, 2), ("a", 3, 4)],
                        [("a", 1, 2), ("b", 0, 2)], [("a", 1, 2), ("c", 2, 3)]]:
            with self.assertRaises(ValueError):
                mp.calibrate(nodes, anchors)

    def test_short_arc(self):
        curve = mp.edge_curve(-3 + 4j, -3 - 4j, 0j)
        self.assertAlmostEqual(curve(0.5), -5)
        self.assertAlmostEqual(curve(1), -3 - 4j)

    def test_duelist_center_and_class_overrides(self):
        graph = json.loads(mp.GRAPH.read_text(encoding="utf-8"))
        if graph["meta"]["data_version"] != "1.0" or graph["meta"]["source_type"] != "poe2db":
            self.skipTest("职业锚点样本来自 poe2db 1.0")
        raw = mp.raw_tree(graph)
        duel = mp.class_nodes(graph, raw, "Duelist")
        merc = mp.class_nodes(graph, raw, "Mercenary")
        for name in ("勇氣與榮耀", "勇氣和榮耀", "Guts and Glory", "63630", "44605"):
            self.assertEqual(mp.center_id(duel, name), "44605")
        self.assertEqual(duel["44605"]["override_id"], "63630")
        self.assertTrue(merc["44605"]["name"].startswith("Remorseless"))
        self.assertTrue(graph["nodes"]["44605"]["name"].startswith("Remorseless"))
        self.assertTrue(duel["41210"]["name"].startswith("Armed to the Teeth"))
        for i in ("59915", "13081", "44605", "8092", "59028", "41210", "43578"):
            self.assertNotIn("投射物", "".join(duel[i]["stats"]))
        with self.assertRaises(ValueError):
            mp.center_id(merc, "Guts and Glory")
        with self.assertRaises(ValueError):
            mp.center_id(duel, "Attack Speed")
        with self.assertRaises(ValueError):
            mp.class_nodes(graph, raw, "unknown")

    def test_center_is_fixed_when_other_landmarks_are_noisy(self):
        nodes = {"a": {"x": 5, "y": 3}, "b": {"x": 15, "y": 3}}
        scale, offset, errors = mp.calibrate(nodes, [("a", 100, 100), ("b", 120, 101)],
                                            fixed_center=True)
        self.assertAlmostEqual(scale, 2)
        self.assertAlmostEqual(scale * complex(5, 3) + offset, complex(100, 100))
        self.assertEqual(errors, [0, 1])

    def test_game_arc_across_groups(self):
        graph = json.loads(mp.GRAPH.read_text(encoding="utf-8"))
        if graph["meta"]["data_version"] != "1.0" or graph["meta"]["source_type"] != "poe2db":
            self.skipTest("圆弧样本来自 poe2db 1.0")
        center = mp.game_arc_centers(graph)["43578", "49657"]
        self.assertAlmostEqual(center, complex(-309.803, 3980.93), places=2)

    def test_game_occluded_start_requires_evidence(self):
        class Pixels:
            def __getitem__(self, xy):
                x, y = xy
                if 90 <= x <= 150 and y == 50:
                    return (240, 245, 230)
                if any(5 <= abs(complex(x - cx, y - 50)) <= 7 for cx in (90, 150)):
                    return (210, 160, 90)
                return (0, 0, 0)

        class Screenshot:
            width, height = size = (200, 100)

            def convert(self, mode):
                return self

            def load(self):
                return Pixels()

        graph = {"nodes": {}, "meta": {"data_version": "test"}}
        for i, x, neighbors in [("1", 0, ["2"]), ("2", 500, ["1", "3"]), ("3", 1000, ["2"])]:
            graph["nodes"][i] = dict(x=x, y=0, node_type="职业起点" if i == "1" else "小天赋",
                                     name=i, neighbors=neighbors, group=i, orbit=0, ascendancy="")
        anchors = [("2", 90, 50), ("3", 150, 50)]
        with patch.object(mp, "game_arc_centers", return_value={}):
            result = mp.match(graph, Screenshot(), anchors, game=True)
            self.assertEqual(result["inferred_start_links"], [("1", "2")])
            self.assertEqual(result["edges_with_coverage"], [("2", "3", 1)])
            cropped = mp.match(graph, Screenshot(), anchors, game=True, bounds=(55, 0, 200, 100))
            self.assertEqual(cropped["candidates"], [])
            self.assertEqual(len(cropped["review_groups"]), 1)


@unittest.skipIf(Image is None, "可选依赖 Pillow 未安装")
class ScreenshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = json.loads(mp.GRAPH.read_text(encoding="utf-8"))
        cls.assets = mp.GRAPH.parents[2] / "assets/screenshots"
        if cls.graph["meta"]["data_version"] != "1.0":
            raise unittest.SkipTest("样图的标定坐标针对 1.0 天赋图")

    def test_planner(self):
        anchors = [("54447", 409, 323), ("50986", 409, 468),
                   ("61525", 348, 360), ("44683", 471, 360)]
        with Image.open(self.assets / "demo-passive-planner.jpg") as image:
            r = mp.match(self.graph, image, anchors, probes=[(433, 248)], bounds=(13, 65, 800, 580))
        self.assertEqual(r["probes"][0]["candidates"][0]["id"], "2254")
        self.assertEqual({n["id"] for n in r["candidates"]},
                         set("44871 30346 29695 43736 2254 60685 42736 4203 30555 53960 49220".split()))

    def test_center_only_matches_client_landmarks(self):
        if self.graph["meta"]["source_type"] != "poe2db":
            self.skipTest("客户端标定基于 poe2db")
        # 只保存实测坐标，不把个人游戏截图放入仓库。空白画面不能报已点亮。
        probes = [(1237, 565), (1091, 1043), (1793, 1319)]
        image = Image.new("RGB", (2560, 1440))
        r = mp.match(self.graph, image, center_node="勇氣與榮耀", probes=probes)
        self.assertTrue(r["game"])
        self.assertEqual(r["scale_source"], "fixed")
        self.assertEqual(r["scale"], mp.GAME_SCALE)
        self.assertEqual(r["anchors"], [["44605", 1279.5, 719.5]])
        self.assertTrue(r["class_inferred"])
        self.assertEqual(r["class_name"], "Duelist")
        self.assertEqual(r["center_node"]["override_id"], "63630")
        self.assertEqual(r["candidates"], [])
        self.assertTrue(r["excluded_overlays"])
        for probe, node_id in zip(r["probes"], ("59915", "47363", "18923")):
            self.assertEqual(probe["candidates"][0]["id"], node_id)
            self.assertLess(probe["candidates"][0]["distance"], 1)

        with self.assertRaises(ValueError):
            mp.match(self.graph, image, center_node="勇氣與榮耀", class_name="Mercenary")
        with self.assertRaises(ValueError):
            mp.match(self.graph, image)

    def test_extra_anchor_recalibrates_instead_of_using_preset(self):
        graph = {"meta": {"data_version": "test"}, "nodes": {
            i: dict(name=i, node_type="小天赋", x=x, y=0, neighbors=[])
            for i, x in (("1", 0), ("2", 100))
        }}
        image = Image.new("RGB", (201, 101))
        r = mp.match(graph, image, [("2", 130, 50)], center_node="1")
        self.assertEqual(r["scale_source"], "calibrated")
        self.assertAlmostEqual(r["scale"], 0.3)
        self.assertEqual(r["offset"], [100, 50])
        self.assertFalse(r["excluded_overlays"])

    def test_tutorial_route_not_all_gold_pixels(self):
        anchors = [("54447", 953, 1987), ("45918", 135, 903), ("57513", 1516, 713)]
        with Image.open(self.assets / "tutorial/11-tree-bfs.jpg") as image:
            r = mp.match(self.graph, image, anchors, probes=[(282, 545)], bounds=(53, 325, 1599, 2376))
            with self.assertRaises(ValueError):
                mp.match(self.graph, image, anchors + [("46742", 900, 300)])
        self.assertEqual(r["probes"][0]["candidates"][0]["id"], "46742")
        self.assertEqual([g["starts"] for g in r["routes"]], [["54447"]])
        self.assertTrue(r["review_groups"])
        self.assertEqual({n["id"] for n in r["candidates"]}, set((
            "4739 22419 18407 47555 53697 3041 19240 46358 30979 44733 1433 31238 45918 "
            "34840 29148 11679 15885 49512 14543 3025 38732 17672 35896 55668 29240 57513"
        ).split()))

    def test_crop_without_start_requires_review(self):
        anchors = [("45918", 135, 903), ("57513", 1516, 713), ("46742", 282, 545)]
        with Image.open(self.assets / "tutorial/11-tree-bfs.jpg") as image:
            r = mp.match(self.graph, image, anchors, bounds=(53, 325, 1599, 1050))
        self.assertEqual(r["candidates"], [])
        self.assertTrue(any({"45918", "57513"} <= {n["id"] for n in group}
                            for group in r["review_groups"]))

    def test_invalid_region_and_threshold(self):
        anchors = [("54447", 409, 323), ("50986", 409, 468)]
        with Image.open(self.assets / "demo-passive-planner.jpg") as image:
            for params in ({"bounds": (10, 20, 20, 10)}, {"bounds": (0, 0, 100, 100)},
                           {"threshold": 0}, {"min_red": 256}, {"probes": [(float("nan"), 10)]}):
                with self.subTest(params=params), self.assertRaises(ValueError):
                    mp.match(self.graph, image, anchors, **params)
