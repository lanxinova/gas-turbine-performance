# 燃机与联合循环性能 · AI 交接

仓库 `lanxinova/gas-turbine-performance`，默认分支 `main`，本指南核对的源码提交 `d058cedb7c715769c5e49bfca23eacf4de983f59`。

## 接手顺序

读取 [AGENTS.md](AGENTS.md)、[README.md](README.md) 和主仓 [AI 导入指南](https://github.com/lanxinova/smart-power-plant/blob/main/AI-IMPORT.md)。开发前对照中央任务台账、目标分支和 Git 状态。复现时按需检出本页固定提交。

## 业务链路

登记燃机、余热锅炉、汽机与联合循环单元 → 输入读数和性能基线 → 计算性能并查看偏差。

## 源码入口

- [backend/app/routers/performance.py](backend/app/routers/performance.py)
- [backend/app/routers/baselines.py](backend/app/routers/baselines.py)
- [backend/app/routers/integration.py](backend/app/routers/integration.py)
- [backend/app/services/gas_lineage_preview.py](backend/app/services/gas_lineage_preview.py)
- [backend/app/services/performance_calc.py](backend/app/services/performance_calc.py)
- [backend/app/services/fuel_cache.py](backend/app/services/fuel_cache.py)
- [frontend/src/pages/GasLineagePreview.tsx](frontend/src/pages/GasLineagePreview.tsx)

## 改动时优先核查

- 区分设备与联合循环边界以及测量读数、基线和燃料来源；关注缺测、缓存失效和计算口径。
- 计算输出用于辅助分析，改燃气契约时查 gas-fuel-metering 上游数据与缓存回退。

## 局部回归

按仓内 README 和 [CI 配置](.github/workflows/quality.yml) 安装依赖。建议先在新终端复跑任务相关用例，再按 CI 扩大验证范围。

```bash
cd backend
python -m pytest -q tests/test_performance_calc.py tests/test_readings_perf.py tests/test_integration_upload.py
```

界面改动在 `frontend/` 运行 `npm ci && npm run build`。交接时保存实际 SHA、复跑结果与未覆盖边界。演示和验证使用虚构数据。
