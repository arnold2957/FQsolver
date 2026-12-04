# WoW Forever 配装求解器 · 静态网页版

作者：**@德德Dellyla**

纯静态网页版：没有后端，打开页面后由浏览器本地运行 Pyodide + `scipy.optimize.milp` 完成求解。装备数据、屏蔽列表和设置全部保存在本机浏览器里，不会上传。

> 非官方工具，与暴雪娱乐、网易及 WoW Forever 服务器运营方均无关联。
> 仅供学习与交流。

## 和本地 Python 版的区别

| | 本地 Python 版 | 静态网页版 |
|---|---|---|
| 求解位置 | 本机 Python | 本机浏览器（Pyodide / WebAssembly） |
| 后端 | 需要 `web_app.py` | 不需要 |
| 屏蔽列表 | `blocklist.json` | `localStorage`，可导出/导入 JSON |
| 部署 | 下载运行 | 任意静态托管，例如 GitHub Pages |
| 首次加载 | 无 | 约 34 MB（Pyodide + scipy/numpy/pandas） |

## 功能

- 任意属性约束与目标最大化
- 任意 A → B 属性折算
- 「不使用 / 暂时忽略」两种屏蔽列表，暂时忽略支持一键清空
- 关键词屏蔽
- 物品名称可跳转到 Wowhead 物品页
- 戒指、饰品强制两件不同
- 屏蔽列表导出 / 导入
- Service Worker 缓存，第二次打开基本不再下载 Pyodide
- 适配 GitHub Pages 子路径部署

## 本地试运行

```bash
cd web-static
python -m http.server 8780
```

打开 `http://127.0.0.1:8780`。

> 直接双击 `index.html`（`file://`）不行，浏览器会限制 Web Worker / 模块加载，必须通过 HTTP 访问。

## 部署到 GitHub Pages

推荐用一个独立分支发布，避免把 Python 版和静态版混在一起：

```bash
# 在仓库根目录
git subtree push --prefix web-static origin gh-pages
```

或者手动：

1. 新建 `gh-pages` 分支
2. 把 `web-static/` 里的全部文件放到该分支根目录
3. push
4. GitHub 仓库 Settings → Pages → Source 选择 `gh-pages` 分支

也可以把 `web-static/` 复制到 `docs/`，然后 Pages Source 选 `main /docs`。

## 更新静态版数据

如果根目录的 `solver_items.csv` / `solver_sets.csv` 有更新，同步到静态版：

```bash
python build_static.py
```

`build_static.py` 会复制：

- `solve_gear.py`
- `solver_items.csv`
- `solver_sets.csv`

前端页面和 Worker 不需要改。原始数据生成管线不在本仓库内。

## 更新静态文件后

Service Worker 会缓存页面文件。修改 `index.html`、`worker.js`、`solve_gear.py` 等静态文件后，请把 `sw.js` 里的：

```js
const VERSION = "v7";
```

改成新版本号（例如 `v6`），否则已经访问过的用户可能继续使用旧缓存。

## 状态存储

浏览器 localStorage 键名：

- `wow-gear-blocklist-v1`：屏蔽列表
- `wow-gear-settings-v1`：约束、目标、折算规则、双持/持盾开关

清空浏览器站点数据会清空这些状态，建议定期用「导出屏蔽列表」备份。

## 文件说明

| 文件 | 说明 |
|---|---|
| `index.html` | 页面与本地 API 层 |
| `worker.js` | module worker，加载 Pyodide 并处理求解 |
| `worker_py.py` | 在 Pyodide 中调用 `solve_gear.py` |
| `solve_gear.py` | 求解核心（与 Python 版相同） |
| `pyodide-module.js` | Pyodide 的 ES module 入口 |
| `solver_items.csv` | 装备数据 |
| `solver_sets.csv` | 套装数据 |
| `sw.js` | Service Worker 缓存 |
| `vendor/pyodide/` | 自托管的 Pyodide 运行时与 numpy / pandas / scipy |

## 关于 Pyodide 的加载

Pyodide 运行时和 numpy / pandas / scipy 已经自托管在 `vendor/pyodide/`，**不依赖 CDN**。

- 首次打开从本站下载约 34 MB，之后由 Service Worker 缓存
- 重新下载 / 更新依赖：在仓库根目录运行

```bash
python vendor_pyodide.py
```

该脚本会读取 Pyodide lock 文件，自动下载运行时和 numpy / pandas / scipy 的完整依赖，放到 `web-static/vendor/pyodide/`。执行时需要能访问一次 jsDelivr；文件下载完成后，实际访问网页不再需要 CDN。

## 浏览器要求

- 支持 module worker、WebAssembly、Service Worker 的现代浏览器
- 建议桌面版 Chrome / Edge / Firefox
- 移动端可以运行，但首次加载和内存占用较高

## 第三方组件

- [Pyodide](https://pyodide.org/) — MPL-2.0
- NumPy / SciPy / pandas — BSD 系列许可证

## 署名与免责声明

- 作者：**@德德Dellyla**
- 本项目不包含游戏客户端美术资源
- 本项目为玩家自制工具，非官方产品
