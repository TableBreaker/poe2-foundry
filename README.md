# PoE2 Foundry 离线图鉴

这个分支保留《流放之路 2》的中文数据、检索工具和本地天赋规划器。可以直接从 Python 查询，也可以在浏览器中查看图鉴。两种方式都无需配置模型、账户或密钥。

## 快速开始

使用 Python 3.9 或更高版本。图鉴和数据库只依赖 Python 标准库。

```sh
git clone -b develop git@github.com:TableBreaker/poe2-foundry.git
cd poe2-foundry
python web_ui.py
```

Windows 可双击 `start.bat`，macOS 可使用 `start.command`。服务默认监听 [127.0.0.1:8765](http://127.0.0.1:8765)，端口占用时按终端输出访问。加 `--no-browser` 可以只启动服务。桌面快捷方式可用 `python shortcut.py` 创建。

[图鉴操作说明](TUTORIAL.md) 包含装备、词缀、技能和天赋规划的使用方法。

## 直接调用数据库

在仓库根目录运行以下 Python 代码。每个进程只需加载一次数据库。

```python
from database import DATA_PATH, ModDatabase

db = ModDatabase(DATA_PATH)
print(db.get_skill_detail("Lightning_Arrow")["name"])
print(db.search_uniques(keywords=["猎首"])["items"][0]["name"])
print(db.search_mods(category="戒指", keywords=["火焰抗性"], max_ilvl=80)["grouped_count"])
print(db.shortest_passive_path("女巫", ["心灵升华", "异能魔力"])["total_points_required"])
```

多目标路线采用贪心算法，可能存在更省点的路径。技能数值排行按表头和数值筛选，涉及伤害上限或复合条件时请核对原始等级表。

## 天赋树截图匹配（实验性）

[`match_passives.py`](match_passives.py) 用已知节点校准截图的缩放和平移，沿天赋图的直线和圆弧检查金色高亮。脚本在本地读取图片和数据库，向标准输出打印 JSON，不修改图片或存档。

### 游戏截图只用一个中心锚点

保持 **2560×1440 原图**和标定时的游戏缩放。搜索一个天赋并让它居中，移开鼠标，等镜头停稳再截图。下次只需提供图片和中心天赋名。

```sh
python -m pip install Pillow
python -X utf8 match_passives.py screenshot.png --center "勇氣與榮耀"
```

单独使用 `--center` 会自动开启游戏模式，按固定比例 **0.144036 像素/天赋图坐标单位** 换算。该值取自两张同一缩放的截图。脚本在此分辨率下排除固定标题、右侧搜索栏、底部技能栏等遮挡。手动指定 `--bounds` 会改用指定区域。

如果中心天赋的替换名称或替换 ID 只属于一个职业，脚本会自动推断该职业，例如上例中的决斗者。通用天赋或位置 ID 请显式指定职业。名称重复时请用位置 ID。

```sh
python -X utf8 match_passives.py screenshot.png --class-name Duelist --center 44605
```

职业共用起点时，同一位置的天赋名称和效果可能不同。脚本保留图上的位置 ID，按职业的 `overridePairs` 读取 `skillOverrides`。例如位置 44605 对应决斗者的 63630（Guts and Glory）或佣兵的 55544（Remorseless）。检查报告里的 `class_name` 和 `class_inferred`。无法确定职业时会输出 `class_warning`。

中心点只用于定位，搜索高亮不会直接计入加点。单点模式下 `scale_source` 为 `fixed`，中心误差为零无法证明缩放准确。可用 `--probe X Y` 核对远处节点。若原图未居中但比例未变，可用 `--game --class-name Duelist --anchor 44605 X Y` 指定一个已知节点的像素位置。若改变了缩放或分辨率，请按下文重新标定。

### 复现规划器样图

只有截图识别需要 Pillow。以下命令可直接在仓库根目录复现两张样图的结果。

```sh
python -X utf8 match_passives.py assets/screenshots/demo-passive-planner.jpg --anchor 54447 409 323 --anchor 50986 409 468 --anchor 61525 348 360 --anchor 44683 471 360 --bounds 13 65 800 580 --probe 433 248
python -X utf8 match_passives.py assets/screenshots/tutorial/11-tree-bfs.jpg --anchor 54447 953 1987 --anchor 45918 135 903 --anchor 57513 1516 713 --bounds 53 325 1599 2376 --probe 282 545
python -m unittest tests.test_match_passives -v
```

用仓库的 1.0 天赋图，两张样图分别得到 11 个和 26 个候选节点，不计起点。第二张展示的是规划路线。脚本目前无法区分预览、推荐和实际加点。

游戏客户端截图请加 `--game`。该模式读取同版本 `raw_tree_cn.json` 中跨组连线的圆心，同时检查高亮线和节点金框。用 `--bounds` 排除标题、聊天窗和技能栏。展开的升华树会移动到主树起点附近，需要单独标定和运行。若职业起点在范围内，且仅一个直接相邻的主树节点接入了高亮路线，脚本可能推断起点的第一条连线。请核对 `inferred_start_links`，这些推断不计入像素测得的 `edges_with_coverage`。目前在两张同一角色的 2560×1440 客户端截图上试过，其他缩放和画面设置仍需验证。

### 重新标定缩放

用 `--game --center` 加至少一个较远的 `--anchor` 可以重新拟合比例，固定中心不变。多个地标可以检查误差。以下坐标只适用于本次 2560×1440 样本。

```sh
python -X utf8 match_passives.py screenshot.png --game --class-name Duelist --center "Guts and Glory" --anchor 59915 1237 565 --anchor 47363 1091 1043 --anchor 18923 1793 1319 --bounds 950 520 1860 1416
```

如果没有固定中心，可用多个普通标定点。

1. 保留原图比例、职业起点和点亮路径，关闭路线预览，移开悬浮卡。未使用固定中心时建议清空搜索。裁图或改变缩放后需要重新标定。
2. 在 [天赋图数据](output/passive_tree/poe2_passive_graph.json) 的 `class_starts` 或 `nodes` 中找出标志性节点 ID。用 `--anchor ID X Y` 指定至少两个相距较远的节点中心，建议选三个分布在不同方向的节点。坐标从原图左上角开始，向右、向下递增。
3. 可用 `--bounds 左 上 右 下` 排除面板，右边界和下边界不包含在内。用 `--probe X Y` 检查一个未参与标定的节点。所有参数均使用原图像素坐标。
4. 先看 `anchor_errors_px` 和 `probes` 中的像素偏差。确认定位正确后，再看 `routes` 和 `candidates`。缺少起点或同时连到多个起点的片段放在 `review_groups`，不会自动补路。

`edges_with_coverage` 每行记录两端 ID 和连线中段的高亮采样命中比例。可用 `--threshold` 调整覆盖率下限（默认 0.8），用 `--min-red` 调整红通道亮度下限（默认 135）。遮挡、其他颜色的武器组和单独点亮的节点都可能漏检。复测时可从 JSON 取回标定点、识别范围和阈值。

## 内置离线知识库总览

所有数据均抓取自 `poe2db.tw/cn/` 并结构化存储于 `output/` 目录：

| 数据模块 | 记录规模 | 核心内容 |
| :--- | :--- | :--- |
| **装备词缀库** | `17,323` 条（43 个装备分类） | 前缀/后缀/腐化/渎灵/增幅器、物等、权重、标签、可出部位 |
| **全量装备底材库** | `1,827` 件（35 部位 / `649` 图标） | 基础物理 DPS、护甲/闪避/护盾/符文结界/精魂/暴击/攻速/格挡排序与固有词缀 |
| **瓦尔宝珠腐化附魔** | `337` 条（31 个装备与珠宝部位） | 同部位普通/魔法/稀有/暗金通用瓦尔腐化池，底材页一键折叠速查 |
| **常规工艺物品库** | `55` 件（含 `55` 枚本地图标） | 提升稀有度通货、强化/移除词缀通货、亵渎骨头与 `27` 种核心做装预兆 |
| **暗金装备库** | `456` 件（含 `456` 张高清图） | 游戏内完整悬浮卡、Cultivated 变异词缀池、自定义标签系统 |
| **技能与辅助库** | `1,119` 颗（含 `1,119` 枚图标） | 主动/辅助/精魂/装备自带技能、`1–40` 级数值表、推荐辅助、Supported By |
| **天赋星图** | `5,422` 有效节点 / `6,604` 条边 | 真实 `(x, y)` 坐标与分组轨道、6 职业组 / 26 个升华起点、23 个涂油专属节点、本地图标与边框图集、加点规划器与 BFS 算点（数据源：poe2db 1.0，中文由编年史正体中文版对照译制（繁转简，6 条错译人工订正）） |
| **升华职业库** | `27` 个升华 / `480` 个节点 | 升华立绘、按起点 BFS 深度排列的完整前置依赖链 |
| **液化情感与涂油** | `27` 种情感 / `957` 条配方 | 完整 3 瓶组合配方，标注 `18` 个涂油专属核心天赋 |
| **官方机制词典** | `769` 条机制词条 | 装备/技能卡片内悬停即查官方机制定义 |

---

## 数据抓取与版本更新

当《流放之路 2》发布新赛季或数值补丁时，可按需重新运行对应的零依赖爬虫脚本刷新本地离线库：

```bash
python3 scrape_poe2db_mods.py          # 刷新 43 类装备词缀（17,323+）
python3 scrape_poe2db_bases.py         # 刷新 35 类装备底材（1,827+）
python3 scrape_poe2db_vaal_enchants.py # 刷新 31 部位瓦尔宝珠腐化附魔（337）
python3 scrape_poe2db_crafting.py      # 刷新 55 件常规工艺与做装预兆
python3 scrape_poe2db_uniques.py       # 刷新暗金列表与图片
python3 scrape_poe2db_details.py       # 刷新暗金游戏内完整详情卡
python3 scrape_poe2db_gems.py          # 刷新全量技能/辅助宝石与图标
python3 scrape_poe2db_gem_details.py   # 刷新 1-40 级数值表与推荐辅助
python3 scrape_poe2db_keywords.py      # 刷新官方机制词典
python3 scrape_poe2db_tree.py          # 刷新天赋树节点、坐标、边图、分组轨道与图标图集
python3 scrape_poe2db_ascendancies.py  # 刷新 27 个升华职业与节点依赖
python3 scrape_poe2db_emotions.py      # 刷新液化情感与涂油配方
```

### 抓完自检

刷新数据后跑一遍结构自检，避免把半截数据带进仓库：

```bash
python3 data_health.py            # 人类可读报告；有 error 时退出码 1
python3 data_health.py --quiet    # 只输出结论（适合塞进脚本/CI）
python3 data_health.py --json     # 机器可读
python3 data_health.py --no-assets  # 跳过图片落地检查（只想查 JSON 时更快）
```

它校验的是**结构与引用完整性**：词缀字段是否齐全、天赋图邻居是否可解析、主树是否连通、机制别名索引是否自洽、涂油是否标准 3 瓶、引用的图标是否真的落在磁盘上。规模异常、少量孤点这类「数据源本身就不完美」的情况只报 warn，不会把自检判死。

退出码：`0` 无 error ｜ `1` 有 error ｜ `2` 数据文件读不出来。

---

## 运行测试

```sh
python -m unittest discover -s tests -t .
```

## 更新日志与开源协议

- 上游版本历史见 [CHANGELOG.md](CHANGELOG.md)。
- 代码部分采用 [MIT License](LICENSE) 开源。
- **数据声明**：所有《流放之路 2》游戏文本、数值与美术资源版权归 **Grinding Gear Games** 所有，离线中文数据整理自 **[poe2db.tw](https://poe2db.tw/cn/)**，本项目仅用于个人学习与构筑研究，请勿用于商业用途。
