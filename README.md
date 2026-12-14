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
