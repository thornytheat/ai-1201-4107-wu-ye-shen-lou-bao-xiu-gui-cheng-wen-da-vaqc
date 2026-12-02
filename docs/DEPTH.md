# 物业渗漏保修规程问答业务模块和回归

- 领域为 AI/ML - 搜索与推荐。
- 物业保修坐席由楼栋保修规程条款与授权生成带条款证据或转人工的保修答复。
- 状态路径为 规程版及撤回 → 楼栋权限 → 查全同版本段落 → 带出处的会话答复。

## 功能模块

| 模块 | 工作内容 | 入口 | 核心文件 | 测试 |
| --- | --- | --- | --- | --- |
| M1 保修版本簿 | 保修版本簿 | `/api/warranty/answer` | `src/property_warranty/warranty_register/contracts.py` `src/property_warranty/warranty_register/index_storage.py` `src/property_warranty/warranty_register/service.py` | `tests/test_warranty_register.py` |
| M2 保修追问 | 保修追问 | `/api/warranty/answer` | `src/property_warranty/repair_dialogue/contracts.py` `src/property_warranty/repair_dialogue/formulation.py` `src/property_warranty/repair_dialogue/service.py` | `tests/test_repair_dialogue.py` |
| M3 条款段落召回 | 条款段落召回 | `/api/warranty/answer` | `src/property_warranty/clause_postings/contracts.py` `src/property_warranty/clause_postings/matching.py` `src/property_warranty/clause_postings/service.py` | `tests/test_clause_postings.py` |
| M4 楼栋可见性 | 楼栋可见性 | `/api/warranty/answer` | `src/property_warranty/building_permissions/contracts.py` `src/property_warranty/building_permissions/conditions.py` `src/property_warranty/building_permissions/service.py` | `tests/test_building_permissions.py` |
| M5 生效证据提取 | 生效证据提取 | `/api/warranty/answer` | `src/property_warranty/warranty_evidence/contracts.py` `src/property_warranty/warranty_evidence/observations.py` `src/property_warranty/warranty_evidence/service.py` | `tests/test_warranty_evidence.py` |
| M6 证据优选 | 证据优选 | `/api/warranty/answer` | `src/property_warranty/clause_selection/contracts.py` `src/property_warranty/clause_selection/selection.py` `src/property_warranty/clause_selection/service.py` | `tests/test_clause_selection.py` |
| M7 保修回复 | 保修回复 | `/api/warranty/answer` | `src/property_warranty/warranty_reply/contracts.py` `src/property_warranty/warranty_reply/receipt.py` `src/property_warranty/warranty_reply/service.py` | `tests/test_warranty_reply.py` |
| M8 楼栋换版裁定 | 配对条款逐楼栋启用裁定 | `/api/releases` `/api/buildings` | `src/property_warranty/building_rollout/contracts.py` `src/property_warranty/building_rollout/adjudication.py` `src/property_warranty/warranty_register/service.py` | `tests/test_building_rollout.py` |

## 边界条件与证据

| 类型 | 触发 | 影响 | 处理 | 处理位置 | 测试 |
| --- | --- | --- | --- | --- | --- |
| TRAP-54 | 发布版本与倒排错配 | 变更后历史版误用新倒排 | 按历史版本读取索引并验证回滚 | `src/property_warranty/warranty_register/index_storage.py` | `tests/test_warranty_register.py::TestReleaseLedger::test_release_restores_previous_postings` |
| TRAP-45 | Unicode 展开偏移 | 用归一化字符位置切原文 | 保留原始字符区间 | `src/property_warranty/repair_dialogue/formulation.py` | `tests/test_repair_dialogue.py::TestQueryIntake::test_offsets_point_back_to_original_input` |
| TRAP-53 | 批次内输入顺序变化 | 同一个检索被同批其他记录影响 | 按独立查询评分并确定性打破并列 | `src/property_warranty/clause_postings/matching.py` | `tests/test_clause_postings.py::TestRetrieval::test_permuting_visible_records_keeps_same_order` |
| TRAP-44 | 异常行污染候选 | 无效时钟越过资格筛选 | 逐条掩码和记录原因 | `src/property_warranty/building_permissions/conditions.py` | `tests/test_building_permissions.py::TestEligibility::test_malformed_dates_are_masked_independently` |
| TRAP-42 | 观察数据发生在请求以后 | 未来记录抬高线上值 | 观测和接收时间同时对齐 | `src/property_warranty/warranty_evidence/observations.py` | `tests/test_warranty_evidence.py::TestOperationalSignals::test_invalid_source_clock_is_excluded` |
| TRAP-32 | 无效排序数值 | NaN 破坏顺序和 JSON | 在排序前拦截非有限值 | `src/property_warranty/clause_selection/selection.py` | `tests/test_clause_selection.py::TestLiveSelection::test_irrelevant_numeric_outlier_does_not_propagate` |
| TRAP-19 | 异常发布中的业务前置条件 | 按正常流程继续下发项目 | 输出领域兜底或对应经核验的备用估算 | `src/property_warranty/warranty_reply/receipt.py` | `tests/test_warranty_reply.py::TestIssuedResult::test_malformed_input_yields_an_auditable_fallback` |
| ROLLOUT-1 | 配对条款一条未核准 | 整批换版被误判为全部失败或全部生效 | 逐对核对核准状态，未过楼栋 `held` 并保留上一启用版，已过楼栋照常 `enabled` | `src/property_warranty/building_rollout/adjudication.py` | `tests/test_building_rollout.py::TestAdjudicationReceipt::test_publish_result_reconciles_with_building_enablement` |
| ROLLOUT-2 | 两楼共用新叫法，单楼启用波及他楼口径 | 全局别名/最新对象权威把暂扣楼栋切到新规 | 查询按楼栋指针解析发布，并以该版自身记录、授权与规则构造视图 | `src/property_warranty/warranty_register/service.py` | `tests/test_building_rollout.py::TestBuildingScopedAnswers::test_shared_new_name_cannot_change_jia_caliber` |
| ROLLOUT-3 | 发布回执丢失后重试 | 同一批重复生效、指针重复推进 | `operation_id` 冻结回执，裁定与 `building_releases` 写入同一事务，重放返回同一回执 | `src/property_warranty/warranty_register/service.py` | `tests/test_building_rollout.py::TestAdjudicationReceipt::test_retry_with_lost_receipt_applies_batch_once` |
| ROLLOUT-4 | 未参加修订楼栋 | 新别名/新行改变原问法结果 | 覆盖名册中未参与楼栋 `pinned` 到原发布，原问法命中原条款 | `src/property_warranty/building_rollout/adjudication.py` | `tests/test_building_rollout.py::TestBuildingScopedAnswers::test_non_participating_bing_still_finds_original_clause` |
