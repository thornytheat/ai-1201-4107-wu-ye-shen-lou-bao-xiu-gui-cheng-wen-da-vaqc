> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 物业渗漏保修规程问答

物业保修坐席维护楼栋保修规程条款与授权，生成带条款证据或转人工的保修答复。用当前物业手册回答保修受理、报修资料和入户查勘追问。仅在有当前有效原文时输出逐条引文。

## 快速运行

在工程根目录执行以下命令。Python 使用 3.11，运行只需要标准库。

```sh
PYTHONPATH=src python3 -m property_warranty demo
PYTHONPATH=src python3 -m property_warranty seed
PYTHONPATH=src python3 -m property_warranty request sample_data/request.json
PYTHONPATH=src python3 -m unittest
```

`demo` 单次输出正常请求、增量变更、异常结果和回滚结果，使用临时目录。演示查询为 `ceiling seepage`。楼栋授权变更后，当前和历史查询都清除失效证据，并转物业坐席。

容器启动后可查看服务状态及当前发布版。

```sh
docker compose up -d --build
curl -sf http://127.0.0.1:18206/healthz
curl -sf http://127.0.0.1:18206/routes
curl -sf http://127.0.0.1:18206/api/warranty/answer \
  -H 'Content-Type: application/json' --data-binary @sample_data/request.json
```

`seed`、`request`、`publish`、`rollback`、`health`、`routes`、`serve` 可通过 `python3 -m property_warranty --help` 查看。`--db` 指定持久化位置，默认 `var/catalog.sqlite`。Compose 数据存放在命名卷中，重建服务容器后仍有效。支持具备 pytest 的环境直接执行 `pytest -q`。

### 楼栋配对换版裁定

一批带新叫法的渗漏条款可声明受理/免责配对（行内 `clause_pair`+`clause_pair_role` 或发布体 `rollout.pairs`）。发布时系统逐楼栋裁定：配对角色齐全且 `approved` 才把该楼栋的启用规程推进到新版；未核准的楼栋保留上一版，旧问法仍命中旧条款；未参加修订的楼栋钉在原发布。同一 `operation_id` 重试只生效一次。完整叙述与字段约定见 [docs/ROLLOUT.md](docs/ROLLOUT.md)，端到端回归见 `tests/test_building_rollout.py`，样例批次为 `sample_data/building_rollout_batch.json`。

```sh
PYTHONPATH=src python3 -m property_warranty seed --sample sample_data/building_rollout.json --db /tmp/rollout.sqlite
PYTHONPATH=src python3 -m property_warranty --db /tmp/rollout.sqlite publish sample_data/building_rollout_batch.json
PYTHONPATH=src python3 -m property_warranty --db /tmp/rollout.sqlite buildings
python3 -m pytest -q tests/test_building_rollout.py
```

## 使用说明

- [接口、数据和发布约定](docs/SPEC.md)
- [业务模块与边界操作](docs/DEPTH.md)
- [实际演练步骤](docs/OPERATIONS.md)
- [楼栋配对条款换版与发布裁定](docs/ROLLOUT.md)
- [维护时的隐私与权限约定](docs/ACCESS.md)
