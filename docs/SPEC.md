# 物业渗漏保修规程问答接口与数据

召回前筛选楼栋和读者角色，句段覆盖率用于检索，引用保留原文字符区间与版本。

## 请求与回复

`POST /api/warranty/answer` 传入 `query`、整数 Unix 秒 `at`、可选 `request_id`、`limit`、`revision`、`previous` 和 `options`。`building` 选择查询区，示例用 `maple`。`options.repair_incident_scope` 可加边界条件。`warranty_scheme_filter` 只能选择发布配置登记的来源。完整可运行请求在 `sample_data/request.json`。

输出结果包含判定时刻、发布版、当前生效版、状态、候选脱落原因与结果凭据。每个 `warranty_clause` 都指向明确的行版本。业务测量字段可随记录携带 `clause_notice_days`、`repair_grade`、`attachment_limit`、`estimated_review_hours`。额外计算值 `estimated_triage_hours` 的单位是 `hours`，并注明规则版本和参与计算的观察批次。

搜索尽量使用发布版与请求时刻确定的输入。相同请求标识携带不同内容或跨当前版本重放时返回 409。分页游标随目录版本失效。问答引用以 Unicode 字符位置切取原文。

## 发布与查询状态

持久化采用SQLite WAL 增量链和逐记录倒排变更。`base` 控制预期版本，`operation_id` 使写入可重试。`upsert` 写入完整行，`remove` 从目录中撤下，`ban` 是不可由回滚恢复的撤销。`settings` 是合并进版本配置的完整顶层字段集合。普通有效窗口统一使用左闭右开区间。`POST /api/rollbacks` 需要 `base`、`to` 与 `operation_id`，回滚生成新版本。

`GET /healthz` 返回就绪状态和版本。`GET /routes` 返回已启用接口。读取请求须用 `application/json`，变更通过环境变量配置的操作员凭据授权。成功为 200，校验错误包含 `error` 与 `message`，过期游标和状态冲突为 409。

## 楼栋启用裁定

发布体可携带 `rollout` 清单（或在行上使用 `clause_pair`/`clause_pair_role` 标签）声明每楼栋的受理（`intake`）与免责（`disclaimer`）配对。发布在同一事务内逐对核对角色行存在且 `approved is true`：全部通过的楼栋把 `building_releases` 指针推进到本次发布；存在未核准/缺失角色的楼栋裁定为 `held`，指针停在上一启用发布；`building_coverage` 中未参与的楼栋裁定为 `pinned`。发布回执新增 `rollout`（含 `state`、`enabled_buildings`、`held_buildings`、`decisions`）与 `building_releases` 映射；`operation_id` 重放返回同一回执。查询未显式带 `revision` 时按 `options.building` 解析楼栋指针，并用该发布自身的记录、授权与规则作答，回复附带 `building_release`；显式 `revision` 优先。`GET /api/buildings` 与 `/healthz.building_releases` 暴露当前指针。详见 [ROLLOUT.md](ROLLOUT.md)。
