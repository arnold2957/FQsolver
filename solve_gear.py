"""WoW Forever 配装线性规划求解核心。作者: @德德Dellyla"""

import numpy as np
import pandas as pd
from scipy.optimize import milp, LinearConstraint, Bounds

# 装备表里的元数据列（非属性列）
ITEM_META_COLS = {"id", "name", "slot_id", "ilvl", "quality", "itemset", "unique"}

# 结果展示时的槽位顺序
SLOT_ORDER = {1: 0, 2: 1, 3: 2, 5: 3, 6: 4, 7: 5, 8: 6, 9: 7,
              10: 8, 16: 9, 11: 10, 12: 11, 13: 12, 14: 13, 21: 14, 17: 15}


def solve_gear_data(
    items_path="solver_items.csv",
    sets_path="solver_sets.csv",
    constraints=None,                           # {属性列: 最低值}，例如 {"int": 50, "defense": 105, "hit": 5}
    target_stat="spell_power",
    tie_break_stats=("defense", "int", "sta"),  # 主目标相同时的次级偏好，可设为 ()
    allow_dual_wield=False,                     # 是否允许双持单手武器
    force_shield=False,                         # 若为 True 则强制持盾，禁用双手武器(17)
    excluded_ids=(),                            # 被屏蔽（不可装备）的装备 id
    conversions=(),                             # 属性折算规则: [{"source": A, "target": B, "ratio": r}]
):
    """构建并求解配装 MILP，返回可直接 JSON 序列化的结果字典。"""
    items = pd.read_csv(items_path)
    sets = pd.read_csv(sets_path)

    excluded = {int(x) for x in excluded_ids}
    if excluded:
        # 只统计/排除当前装备表里真实存在的 id（数据更新后旧屏蔽项可能已不存在）
        excluded &= set(items["id"].astype(int))
        items = items[~items["id"].isin(excluded)].reset_index(drop=True)
    if items.empty:
        return {"success": False, "message": "所有装备都被屏蔽，没有可用的装备。"}

    # 合并同一套装、同一件数档位的多条属性记录（如 set_id=2131 的 2 件套）
    stat_cols = [c for c in sets.columns if c not in ("set_id", "set_name", "pieces")]
    sets_agg = sets.groupby(["set_id", "set_name", "pieces"], as_index=False)[stat_cols].sum()

    item_stat_cols = [c for c in items.columns if c not in ITEM_META_COLS]
    common_stats = [c for c in item_stat_cols if c in sets_agg.columns]

    constraints = {k: float(v) for k, v in (constraints or {}).items() if float(v) > 0}
    if target_stat not in common_stats:
        return {"success": False, "message": f"目标属性不存在: {target_stat}"}
    unknown = [s for s in constraints if s not in common_stats]
    if unknown:
        return {"success": False, "message": f"约束属性不存在: {', '.join(unknown)}"}

    # 属性折算：effective[B] = raw[B] + Σ(ratio × raw[A])
    # 基于原始属性一次性折算，不做递归/链式传导。
    merged = {}
    problems = []
    for rule in conversions or []:
        if not isinstance(rule, dict):
            continue
        source = str(rule.get("source") or "").strip()
        target = str(rule.get("target") or "").strip()
        try:
            ratio = float(rule.get("ratio") or 0)
        except (TypeError, ValueError):
            ratio = 0.0
        if not source or not target:
            problems.append("缺少源属性或目标属性")
            continue
        if source not in common_stats or target not in common_stats:
            problems.append(f"未知属性 {source} -> {target}")
            continue
        if source == target:
            problems.append(f"{source} 不能折算为自身")
            continue
        if ratio <= 0:
            problems.append(f"{source} -> {target} 的比例必须大于 0")
            continue
        key = (source, target)
        if key in merged:
            merged[key]["ratio"] += ratio
        else:
            merged[key] = {"source": source, "target": target, "ratio": ratio}
    if problems:
        return {"success": False, "message": "折算规则无效：" + "；".join(problems)}
    conversions = list(merged.values())

    eff_cache = {}

    def effective_values(stat):
        """返回该属性折算后的 (装备系数, 套装系数)。"""
        if stat in eff_cache:
            return eff_cache[stat]
        item_v = items[stat].values.astype(float).copy()
        set_v = sets_agg[stat].values.astype(float).copy()
        for rule in conversions:
            if rule["target"] == stat:
                item_v += rule["ratio"] * items[rule["source"]].values.astype(float)
                set_v += rule["ratio"] * sets_agg[rule["source"]].values.astype(float)
        eff_cache[stat] = (item_v, set_v)
        return item_v, set_v

    n = len(items)
    m = len(sets_agg)

    # 找出位于多槽位(戒指11/饰品12，双持含单手13)、非唯一且属于套装的装备，防止同一装备穿两件重复计入套装件数
    multi_slots = [11, 12, 13] if allow_dual_wield else [11, 12]
    multi_set_item_idxs = items.index[
        (items["slot_id"].isin(multi_slots)) & (items["unique"] == 0) & (items["itemset"] != 0)
    ].tolist()
    k = len(multi_set_item_idxs)
    z_map = {item_idx: n + m + 1 + pos for pos, item_idx in enumerate(multi_set_item_idxs)}

    # 决策变量布局：
    # [0 .. n-1]       : x_i   第 i 件装备穿戴数量（唯一或单槽位为 0/1，非唯一双槽位为 0/1/2）
    # [n .. n+m-1]     : y_j   第 j 条套装效果是否激活（0/1）
    # [n+m]            : u_2h  是否装备双手武器（0/1）
    # [n+m+1 .. end]   : z_p   非唯一双槽位套装装备的去重指示变量（0/1）
    num_vars = n + m + 1 + k
    idx_2h = n + m

    # 1. 变量上下界与整数约束
    lb = np.zeros(num_vars)
    ub = np.ones(num_vars)
    for i, row in items.iterrows():
        if row["slot_id"] in multi_slots and row["unique"] == 0:
            ub[i] = 2
        # 戒指(11)/饰品(12)各两个槽位，强制佩戴两件不同装备：
        # unique 标记数据不完整，这里不依赖它，直接限制每件最多 1 件
        # （对应槽位仍要求正好 2 件）。
        if row["slot_id"] in (11, 12):
            ub[i] = 1
    if force_shield:
        ub[idx_2h] = 0
    integrality = np.ones(num_vars)

    # 2. 目标函数（milp 默认求最小化，取负号即最大化）
    target_item, target_set = effective_values(target_stat)
    c = np.zeros(num_vars)
    c[:n] = -target_item
    c[n:n + m] = -target_set

    # 极小权重次级偏好（不影响主目标整数最优值）
    tie_breaks = [s for s in tie_break_stats if s in common_stats]
    weights = [1e-4, 1e-7, 1e-10]
    for w, st in zip(weights, tie_breaks):
        item_v, set_v = effective_values(st)
        c[:n] -= w * item_v
        c[n:n + m] -= w * set_v

    # 3. 构造线性约束：lhs <= A @ var <= rhs
    rows, lhs, rhs = [], [], []

    def add_constraint(vec, lo, hi):
        rows.append(vec)
        lhs.append(lo)
        rhs.append(hi)

    # 3.1 常规单槽位各 1 件：头(1) 颈(2) 肩(3) 胸(5) 腰(6) 腿(7) 脚(8) 腕(9) 手(10) 披风(16)
    for s in [1, 2, 3, 5, 6, 7, 8, 9, 10, 16]:
        v = np.zeros(num_vars)
        v[:n][items["slot_id"].values == s] = 1
        add_constraint(v, 1, 1)

    # 3.2 戒指(11) 2 件，饰品(12) 2 件
    for s in [11, 12]:
        v = np.zeros(num_vars)
        v[:n][items["slot_id"].values == s] = 1
        add_constraint(v, 2, 2)

    # 3.3 武器槽位互斥：双手(17) 与 (单手13/主手21 + 盾牌14) 二选一
    v17 = np.zeros(num_vars)
    v17[:n][items["slot_id"].values == 17] = 1
    v17[idx_2h] = -1
    add_constraint(v17, 0, 0)  # sum(slot 17) == u_2h

    if not allow_dual_wield:
        v_mh = np.zeros(num_vars)
        v_mh[:n][items["slot_id"].isin([13, 21]).values] = 1
        v_mh[idx_2h] = 1
        add_constraint(v_mh, 1, 1)  # sum(slot 13, 21) == 1 - u_2h

        v_oh = np.zeros(num_vars)
        v_oh[:n][items["slot_id"].values == 14] = 1
        v_oh[idx_2h] = 1
        add_constraint(v_oh, 1, 1)  # sum(slot 14) == 1 - u_2h
    else:
        v_allw = np.zeros(num_vars)
        v_allw[:n][items["slot_id"].isin([13, 14, 21]).values] = 1
        v_allw[idx_2h] = 2
        add_constraint(v_allw, 2, 2)  # sum(slot 13, 14, 21) == 2*(1 - u_2h)

        for s in [14, 21]:
            vs = np.zeros(num_vars)
            vs[:n][items["slot_id"].values == s] = 1
            vs[idx_2h] = 1
            add_constraint(vs, -np.inf, 1)

    # 3.3.1 未建模的槽位（远程/副手物品/投掷/魔杖/圣物）一律不可装备，
    #       否则这些变量无约束，会被求解器当作“白送属性”塞进来。
    for s in [15, 22, 23, 25, 26, 28]:
        v = np.zeros(num_vars)
        v[:n][items["slot_id"].values == s] = 1
        add_constraint(v, 0, 0)

    # 3.4 套装件数去重：z_p <= x_i
    for item_idx, z_col in z_map.items():
        v = np.zeros(num_vars)
        v[item_idx] = 1
        v[z_col] = -1
        add_constraint(v, 0, np.inf)

    # 3.5 套装触发条件：sum(穿戴该套装的不同装备件数) >= pieces * y_j
    for j, srow in sets_agg.iterrows():
        member_idxs = items.index[items["itemset"] == srow["set_id"]].tolist()
        v = np.zeros(num_vars)
        for i in member_idxs:
            v[z_map[i] if i in z_map else i] = 1
        v[n + j] = -srow["pieces"]
        add_constraint(v, 0, np.inf)

    # 3.6 属性下限约束
    def stat_vector(col):
        v = np.zeros(num_vars)
        item_v, set_v = effective_values(col)
        v[:n] = item_v
        v[n:n + m] = set_v
        return v

    for stat, lo in constraints.items():
        add_constraint(stat_vector(stat), lo, np.inf)

    # 4. 求解
    res = milp(
        c=c,
        integrality=integrality,
        bounds=Bounds(lb, ub),
        constraints=LinearConstraint(np.array(rows), lhs, rhs),
    )

    requirements = {s: constraints[s] for s in constraints if s in common_stats}

    if not res.success:
        return {
            "success": False,
            "message": f"无可行解：{res.message}",
            "target_stat": target_stat,
            "requirements": requirements,
        }

    sol = np.round(res.x).astype(int)
    x_sol = sol[:n]
    y_sol = sol[n:n + m]

    totals = {}
    for col in common_stats:
        totals[col] = round(float(items[col].values @ x_sol + sets_agg[col].values @ y_sol), 4)

    chosen_items = []
    for pos in np.where(x_sol > 0)[0]:
        row = items.iloc[pos]
        chosen_items.append({
            "id": int(row["id"]),
            "name": "" if pd.isna(row["name"]) else str(row["name"]),
            "slot_id": int(row["slot_id"]),
            "quality": int(row["quality"]),
            "itemset": int(row["itemset"]),
            "unique": int(row["unique"]),
            "qty": int(x_sol[pos]),
            "stats": {c: round(float(row[c]), 4) for c in common_stats if float(row[c]) != 0},
        })
    chosen_items.sort(key=lambda r: (SLOT_ORDER.get(r["slot_id"], 99), r["name"]))

    active_sets = []
    for pos in np.where(y_sol > 0)[0]:
        srow = sets_agg.iloc[pos]
        active_sets.append({
            "set_id": int(srow["set_id"]),
            "set_name": "" if pd.isna(srow["set_name"]) else str(srow["set_name"]),
            "pieces": int(srow["pieces"]),
            "stats": {c: round(float(srow[c]), 4) for c in common_stats if float(srow[c]) != 0},
        })

    effective_totals = dict(totals)
    contributions = []
    for rule in conversions:
        source_total = float(totals.get(rule["source"], 0))
        contribution = rule["ratio"] * source_total
        effective_totals[rule["target"]] = round(effective_totals.get(rule["target"], 0) + contribution, 4)
        contributions.append({
            **rule,
            "source_total": round(source_total, 4),
            "contribution": round(contribution, 4),
        })

    base_objective = float(totals.get(target_stat, 0))
    objective = float(effective_totals.get(target_stat, base_objective))
    converted = objective - base_objective

    return {
        "success": True,
        "message": res.message,
        "objective": round(objective, 4),
        "objective_base": round(base_objective, 4),
        "objective_converted": round(converted, 4),
        "effective_totals": effective_totals,
        "conversions": contributions,
        "target_stat": target_stat,
        "totals": totals,
        "requirements": requirements,
        "items": chosen_items,
        "sets": active_sets,
        "item_pool": n,
        "blocked_count": len(excluded),
    }


def solve_gear(
    items_path="solver_items.csv",
    sets_path="solver_sets.csv",
    min_defense=111,
    min_int=150,
    min_hit=0,              # 命中要求（百分比，10 命中等级 = 1%）
    target_stat="spell_power",
    tie_break_stats=("defense", "int", "sta"),  # 主目标相同时的次级偏好，可设为 ()
    allow_dual_wield=False,                     # 是否允许双持单手武器
    force_shield=False,                         # 若为 True 则强制持盾，禁用双手武器(17)
    excluded_ids=(),
    conversions=(),                             # 属性折算规则列表
):
    """命令行友好的包装：求解并打印结果，返回 (配装 DataFrame, 激活套装 DataFrame)。"""
    constraints = {}
    if min_defense:
        constraints["defense"] = min_defense
    if min_int:
        constraints["int"] = min_int
    if min_hit:
        constraints["hit"] = min_hit

    data = solve_gear_data(
        items_path=items_path,
        sets_path=sets_path,
        constraints=constraints,
        target_stat=target_stat,
        tie_break_stats=tie_break_stats,
        allow_dual_wield=allow_dual_wield,
        force_shield=force_shield,
        excluded_ids=excluded_ids,
        conversions=conversions,
    )

    if not data["success"]:
        print(data["message"])
        return None

    totals = data["totals"]
    print(f"求解状态: {data['message']}")
    if data.get("conversions"):
        print(f"最大 {target_stat}: {data['objective']:.1f} "
              f"(基础 {data['objective_base']:.1f} + 折算 {data['objective_converted']:.1f})")
    else:
        print(f"最大 {target_stat}: {int(data['objective'])}")
    print(f"总 defense: {int(totals.get('defense', 0))} (要求 >= {constraints.get('defense', 0)})")
    print(f"总 int:     {int(totals.get('int', 0))} (要求 >= {constraints.get('int', 0)})")
    if "hit" in totals:
        print(f"总 hit:     {totals['hit']:.1f}% (要求 >= {constraints.get('hit', 0)}%)\n")
    else:
        print()

    chosen = pd.DataFrame(data["items"])
    if not chosen.empty:
        chosen = pd.concat(
            [chosen.drop(columns=["stats"]), pd.DataFrame(list(chosen["stats"])).fillna(0)],
            axis=1,
        )
    ch_cols = ["slot_id", "qty", "id", "name", "itemset", "unique", "int", "defense", "spell_power", "sta"]
    ch_cols = [c for c in ch_cols if c in chosen.columns]
    print("【配装明细】")
    print(chosen[ch_cols].to_string(index=False))

    active_sets = pd.DataFrame(data["sets"])
    print("\n【激活套装效果】")
    if active_sets.empty:
        print("无")
    else:
        active_sets = pd.concat(
            [active_sets.drop(columns=["stats"]), pd.DataFrame(list(active_sets["stats"])).fillna(0)],
            axis=1,
        )
        set_cols = ["set_id", "set_name", "pieces", "int", "defense", "spell_power", "sta", "armor"]
        set_cols = [c for c in set_cols if c in active_sets.columns]
        print(active_sets[set_cols].to_string(index=False))

    return chosen, active_sets


if __name__ == "__main__":
    # 验证场景：智力 >= 50、防御等级 >= 105、命中 >= 5%，最大化法术强度
    solve_gear(min_int=50, min_defense=105, min_hit=5, target_stat="spell_power")
