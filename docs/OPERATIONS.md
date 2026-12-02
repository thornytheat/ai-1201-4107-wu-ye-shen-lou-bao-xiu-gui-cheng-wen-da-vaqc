# 物业渗漏保修规程问答运行演练

当物业保修坐席验证一次变更时，先用命令行运行 `PYTHONPATH=src python3 -m property_warranty demo`，核对初始回执和异常回执的 `release` 与 `state`。正常请求为 `ceiling seepage`。楼栋授权变更后，当前和历史查询都清除失效证据，并转物业坐席。

随后启动容器并调用 `/api/warranty/answer`。用样例请求确认当前版本和 `warranty_clause`，再用管理员凭据发布 `sample_data/amendment.json`。正常场景返回 `warranty-cited`。样例事故后预期状态为 `refer-to-property-desk`，恢复请求预期为 `refer-to-property-desk`。

完成时，检查正常与事故状态的原因和观测版本都能对账。重新启动同一数据目录，确认服务继续读取最后版本。遇到 409 时先读取 `/healthz`，审查操作的版本与标识再决定重试。
