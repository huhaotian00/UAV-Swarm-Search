# 基于LLM的无人机集群协同区域搜索系统

课程进度版本 1。项目在 AirSim Blocks 中模拟三架无人机协同搜索矩形区域，使用大模型将自然语言任务转为结构化规划意图，并由本地规则生成、校验和执行航点。

## 复现入口

- [AirSim 安装、规则基线及三机仿真](baseline/README.md)
- [本机模型接入、意图校验、回退和离线重放](stage3/README.md)
- [普通搜索样例](stage3/samples/normal.json) · [R3 优先样例](stage3/samples/priority.json)
- [三机覆盖图](evidence/coverage.svg) · [实验对照表](evidence/comparison.csv) · [覆盖曲线](evidence/coverage-comparison.svg)

## 本版本实测

在 Windows x64、Python 3.12.16 和 AirSim Blocks 1.8.1 上验证。普通规则和 R3 优先规划各在正常通信与固定种子的延迟丢包条件下运行一次。每组均覆盖 24/24 个网格、发现 3/3 个模拟目标，搜索段没有新增碰撞标志。R3 优先规划令 Drone3 先起飞，随后各机并行搜索。四次运行用于验证功能，暂未进行充足重复以判断效率提升。

本机模型为 DeepSeek-R1-Distill-Qwen-1.5B Q8_0。无效输出、超时和端点不可达时回退规则基线。模型有效样例支持离线重放。
