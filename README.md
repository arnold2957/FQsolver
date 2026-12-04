# WoW Forever 配装求解器

作者：**@德德Dellyla**

基于线性规划（MILP）的《魔兽世界：无限 / WoW Forever》配装求解工具。设置属性下限，最大化目标属性，把任意属性按比例折算成另一种属性，并维护「不使用 / 暂时忽略」两种装备屏蔽列表。

> 非官方工具，与暴雪娱乐、网易及 WoW Forever 服务器运营方均无关联。
> 仅供学习与交流。

---

## 功能

- **任意属性约束**：智力、防御等级、命中、精准、五回、法强等，可自由增删
- **任意属性折算**：例如「1 点暴击 ≈ 10 点法术强度」，可添加多条 A → B 规则，折算同时参与目标和约束判定
- **目标最大化**：法术强度、攻击强度、治疗强度、智力、耐力等任意属性
- **两种装备屏蔽**
  - 不使用：确定不用的装备（例如 TAQ 装备）
  - 暂时忽略：可能以后会用的装备，支持「全部取消暂时忽略」
- **关键词屏蔽**：名称包含关键词即屏蔽，例如 `防御之`
- **装备链接**：每件装备名称可跳转到 Wowhead 物品页
- **规则约束**：戒指、饰品强制两件不同；单手/双手/盾牌互斥；绿色随机装备按各部位装等上限过滤
- **本地运行**：数据与屏蔽列表都在本机，不需要账号或服务器

## 快速开始

要求 Python 3.10+。

```bash
pip install -r requirements.txt
python web_app.py --open
```

浏览器会自动打开 `http://127.0.0.1:8000`。也可以双击 Windows 下的 `run.bat`。

换端口：

```bash
python web_app.py --port 9000 --open
```

## 网页版（静态）

`web-static/` 是不需要后端的纯静态版本：

- 浏览器里通过 Pyodide 本地运行同一套 `solve_gear.py`
- 屏蔽列表和设置保存在 localStorage
- 支持导出 / 导入屏蔽列表
- 可直接部署到 GitHub Pages
- Pyodide 运行时与 scipy/numpy/pandas 已自托管，不依赖 CDN
- 首次打开约下载 34MB，之后由 Service Worker 缓存

本地试运行：

```bash
cd web-static
python -m http.server 8780
```

部署与更新说明见 [`web-static/README.md`](web-static/README.md)。

## 使用说明

1. 左侧设置约束，例如「智力 ≥ 50」「防御等级 ≥ 105」「命中 ≥ 5%」
2. 选择要最大化的属性
3. 需要时添加属性折算规则
4. 点「开始求解」
5. 结果中的装备可以直接「不使用」或「暂时忽略」；右侧屏蔽列表可以随时取消
6. 本地 Python 版的屏蔽列表保存在 `blocklist.json`，静态版保存在浏览器 localStorage

## 数据

仓库已包含可直接运行的预生成数据：

- `solver_items.csv`：装备属性表
- `solver_sets.csv`：套装效果表

启动应用和求解不需要联网。

## 项目结构

| 文件 | 说明 |
|---|---|
| `web_app.py` | 本地 HTTP 后端与 API |
| `index.html` | 单页前端 |
| `solve_gear.py` | MILP 求解核心 |
| `solver_items.csv` | 求解器装备表 |
| `solver_sets.csv` | 求解器套装表 |
| `blocklist.example.json` | 屏蔽列表格式示例 |
| `run.bat` | Windows 一键启动 |
| `web-static/` | 纯静态网页版（Pyodide，无后端，可部署 GitHub Pages） |
| `build_static.py` | 把最新求解器与数据同步到 `web-static/` |
| `vendor_pyodide.py` | 下载 Pyodide 运行时与依赖到 `web-static/vendor/pyodide/` |

## 求解模型

- 每件装备一个 0/1（戒指/饰品等双槽位允许 0/1/2，但同一件最多 1 件）
- 套装效果用 0/1 变量表示，按穿戴的不同件数触发
- 武器槽互斥：双手武器 / 单手 + 盾牌
- 目标函数与约束均为属性线性组合，使用 `scipy.optimize.milp`（HiGHS）求解
- 物品量约 3000 件，单次求解通常在数秒内

## 署名与免责声明

- 作者：**@德德Dellyla**
- 本项目不包含游戏客户端美术资源
- 本项目为玩家自制工具，非官方产品

## License

许可证尚未指定。发布前建议选择 MIT 或其他合适的开源协议，并补充 `LICENSE` 文件。
