# 楼栋配对条款换版与发布裁定

本文档描述“一批带新叫法的渗漏条款”从规程发布入口提交后的楼栋级生效规则。实现位于
`src/property_warranty/building_rollout/`，回归测试见 `tests/test_building_rollout.py`，
可运行样例见 `sample_data/building_rollout.json`（场景束）与
`sample_data/building_rollout_batch.json`（直接提交给 `/api/releases` 或
`python -m property_warranty publish` 的批次体）。

## 业务场景到系统行为

| 叙述要求 | 系统行为 | 可观测结果 |
| --- | --- | --- |
| 维护员从发布入口交一批带新叫法的条款 | 批次仍是一次 `publish`（`POST /api/releases` 或 CLI `publish`），沿用 `base`/`operation_id` 增量链 | 回执含 `revision` 与 `rollout` 裁定 |
| 受理、免责是一对条款，一条未核准则该对换版失败 | 按配对逐角色核对：角色行必须在本批 `upsert` 中且 `approved is true`；否则该对 `state=failed`，原因码 `pair-member-unapproved:<role>:<id>` 或 `pair-role-missing:<role>` | 该楼栋裁定 `held`，启用指针停在上一版 |
| 问答保留上一版 | 查询按 `options.building` 解析该楼栋的启用发布指针；被裁定 `held` 的楼栋加载旧发布的完整目录（记录、授权、规则都取自该版） | 旧问法仍引用旧行 `row_version` 与旧原文 |
| 没参加修订的楼栋用原问法仍查到原条款 | `settings.building_coverage` 中未出现在配对里的楼栋被 `pinned` 到当前指针或本批 `base` 发布 | 原问法、原条款、原行版本不变 |
| 回执丢失后重试，同一批只生效一次 | `operation_id` 命中 `applied` 即返回冻结回执；裁定与指针写入与发布同一事务 | 重试回执逐字段相同，`revision` 不前进，指针不重复写 |
| 甲楼免责未核准、乙楼今晚按新规受理、两楼共用一个报修叫法 | 同一批可同时裁定出 `held`（甲）与 `enabled`（乙）；新叫法别名只存在于新发布策略中，甲楼解析到旧发布故不会展开新叫法、也读不到新行 | 乙楼新问法命中新版条款；甲楼原问法命中旧版；甲楼用新叫法探测也不会出现新版引文 |
| 单独启用乙楼可能改掉甲楼口径，由系统裁定 | 启用范围由配对核准状态与覆盖名册在发布事务内裁定，不提供“全局翻转别名/版本”的旁路 | 回执 `rollout.decisions`、`/api/buildings`、CLI `buildings` 与各楼栋实际服务版本一致 |

## 批次格式

配对关系有两种等价声明方式，可同时使用（清单显式绑定优先，行内标签补全）。

### 1. 行内标签（随 `upsert` 行携带）

- `clause_pair`（别名 `clause_pair_id` / `pair_id` / `pair`）：配对标识，同一对的受理与免责行相同。
- `clause_pair_role`（别名 `pair_role` / `clause_role` / `role`）：角色，规范码
  `intake`（受理；接受 `acceptance`、`report-intake`、`受理`、`报修受理` 等）与
  `disclaimer`（免责；接受 `exemption`、`waiver`、`免责`、`免责条款`、`豁免` 等）。
- 楼栋取行的 `area`（与问答侧 `options.building`、`building_coverage` 同一套规范化
  （`strip().casefold()`）名称）；同一配对的行必须属于同一楼栋，否则报
  `conflicting-pair-building`。

### 2. 发布体清单

发布体顶层可带 `rollout`（也接受 `building_rollout` / `rollout_plan` / `pair_rollout`，
或顶层 `pairs` / `clause_pairs` / `buildings`）：

```json
{
  "base": 1,
  "operation_id": "rollout-batch-001",
  "settings": {
    "building_coverage": ["jia", "yi", "bing"],
    "repair_incident_scope_aliases": { "夜间报修": "urgent leak intake tonight" }
  },
  "rollout": {
    "batch_id": "new-repair-names-2026-12-02",
    "pairs": [
      { "pair_id": "jia-repair-pair", "building": "jia",
        "roles": { "intake": "jia-intake-v2", "disclaimer": "jia-disclaimer-v2" } },
      { "pair_id": "yi-repair-pair", "building": "yi",
        "roles": { "intake": "yi-intake-v2", "disclaimer": "yi-disclaimer-v2" } }
    ]
  },
  "upsert": [ /* 配对条款行，可同时带行内标签 */ ]
}
```

清单也支持按楼栋分组：`"rollout": {"buildings": [{"building": "jia", "pairs": [ ... ]}]}`。
未声明 `rollout` 且行内没有配对标签的发布与旧版行为完全一致（不写楼栋指针，查询默认走全局最新发布）。

## 裁定回执

发布成功（HTTP 200 / CLI 输出）在原有 `revision`、`parent`、`upserted` 等字段外增加：

- `rollout`：完整裁定对象；
- `building_releases`：`{楼栋: 该楼栋生效发布号}` 的便捷对账映射。

`rollout` 关键字段：

- `state`：`applied`（参与楼栋全部启用）、`partial`（同时有启用与暂扣）、
  `all-held`（参与楼栋全部暂扣）、`pinned-only`；
- `enabled_buildings` / `held_buildings` / `pinned_buildings`；
- `building_releases`；
- `decisions[]`：每楼栋的 `state`（`enabled` / `held` / `pinned`）、`release`（指针目标）、
  `previous_release`、`reasons`、`pairs[]`（每对的 `state` 与逐角色裁决
  `members[].state` 为 `ready` / `missing` / `unapproved`）。

注意：业务核准未通过属于**逐楼栋暂扣**而非整批 4xx——同一批中已核准的楼栋（如乙楼）
仍在同一新发布上生效；只有清单格式非法、角色无法识别、别名字典非法等输入错误才会抛
`Rejected` 并整体回滚（发布号不前进、指针不写入）。

## 查询解析顺序

`POST /api/warranty/answer`（或 CLI `request`）未显式传顶层 `revision` 时：

1. 取 `options.building`（缺省用当前发布策略的 `building_default`）并规范化；
2. 查 `building_releases` 指针：命中则以该发布为问答版本，并用该发布自身的记录、
   授权与规则构造完整版本视图（避免全局 `latest_objects` 权威把暂扣楼栋的旧行判为失效）；
3. 无指针则沿用全局最新发布（旧行为）。

显式 `revision` 始终优先（历史版本排查用）。回复在楼栋指针生效时额外携带
`building_release`（实际为该楼栋裁定启用的发布号）；`release` 仍是本次作答使用的版本，
`live_release` 仍是目录全局最新发布。

## 对账入口

- `GET /api/buildings`（别名 `GET /api/building-releases`）：返回 `{release, building_releases}`，其中每个楼栋含
  `release/state/operation_id/reasons`；该路由与 `/healthz`（也附带
  `building_releases`）、`/routes` 一样无需读者令牌，变更仍需操作员凭据。
- CLI：`python -m property_warranty --db var/catalog.sqlite buildings`
  （`--db` 放在子命令前后均可）。
- 库内服务入口：`property_warranty.building_rollout.service.adjudicate_publication`
  可直接解析发布体并得到裁定；发布事务内由 `warranty_register` 调用同一裁定引擎。
- 持久化：新表 `building_releases(building PRIMARY KEY, release, state, operation_id, reasons)`
  与发布链同在一个 SQLite 库；WAL、`applied` 回执与进程重启恢复机制不变。

## 演练

```sh
PYTHONPATH=src python3 -m property_warranty seed \
  --sample sample_data/building_rollout.json --db /tmp/rollout-tour.sqlite
PYTHONPATH=src python3 -m property_warranty --db /tmp/rollout-tour.sqlite \
  publish sample_data/building_rollout_batch.json
PYTHONPATH=src python3 -m property_warranty --db /tmp/rollout-tour.sqlite buildings
# 用 sample_data/building_rollout.json 的 queries 中四个请求体分别 request，
# 或直接运行 tests/test_building_rollout.py 查看完整断言。
python3 -m pytest -q tests/test_building_rollout.py
```
