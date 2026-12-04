/* Pyodide 求解 Worker：加载运行时、装备数据和 solve_gear.py，然后处理求解请求。
   使用 module worker（Pyodide 314 不再支持 classic worker）。 */

import { loadPyodide } from "./pyodide-module.js";

// 自托管 Pyodide，避免 CDN 不可达导致 pyodide.asm.mjs 动态导入失败。
const PYODIDE_INDEX = new URL("./vendor/pyodide/", self.location.href).href;

// 数据/求解脚本版本号：更新这些文件时同步修改，避免浏览器 HTTP 缓存继续使用旧数据。
const ASSET_VERSION = "v9";

let pyodide = null;
let readyPromise = null;

function post(message) {
  self.postMessage(message);
}

async function fetchFile(name) {
  const response = await fetch(`${name}?v=${ASSET_VERSION}`, { cache: "force-cache" });
  if (!response.ok) throw new Error(`加载 ${name} 失败: HTTP ${response.status}`);
  return response;
}

async function boot() {
  post({ type: "status", stage: "pyodide", message: "加载 Pyodide 运行时…" });
  pyodide = await loadPyodide({ indexURL: PYODIDE_INDEX });

  post({ type: "status", stage: "packages", message: "加载 numpy / pandas / scipy…" });
  await pyodide.loadPackage(["numpy", "pandas", "scipy"], {
    messageCallback: (line) => {
      if (/^Loading |^Loaded /.test(line)) {
        post({ type: "status", stage: "packages", message: line });
      }
    },
  });

  post({ type: "status", stage: "data", message: "加载装备数据…" });
  for (const name of ["solver_items.csv", "solver_sets.csv"]) {
    const buf = await (await fetchFile(name)).arrayBuffer();
    pyodide.FS.writeFile("/" + name, new Uint8Array(buf));
  }

  const solverCode = await (await fetchFile("solve_gear.py")).text();
  pyodide.FS.writeFile("/solve_gear.py", solverCode);

  const wrapperCode = await (await fetchFile("worker_py.py")).text();
  pyodide.runPython(wrapperCode);

  post({ type: "ready" });
  return pyodide;
}

readyPromise = boot().catch((err) => {
  post({ type: "fatal", error: err && err.message ? err.message : String(err) });
  throw err;
});

self.onmessage = async (event) => {
  const data = event.data || {};
  if (data.type !== "solve") return;

  try {
    const py = await readyPromise;
    const solveRequest = py.globals.get("solve_request");
    const started = performance.now();
    const json = solveRequest(JSON.stringify(data.payload || {}));
    solveRequest.destroy();
    const result = JSON.parse(json);
    result.worker_ms = performance.now() - started;
    post({ id: data.id, ok: true, result });
  } catch (err) {
    post({
      id: data.id,
      ok: false,
      error: err && err.message ? err.message : String(err),
    });
  }
};
