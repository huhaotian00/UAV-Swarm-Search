# 基于LLM的无人机集群协同区域搜索系统

SX2616118 胡昊天 · 04-UAV-Swarm · 版本5（最终版）

系统采用Qwen2.5-VL-3B-Instruct（Q4_K_M量化）解析任务，结合区域划分、覆盖感知航线规划、固定障碍绕行和协同交接，在AirSim Blocks中执行三机搜索。Web控制台展示模拟器画面、覆盖轨迹、模型信息与候选方案比较。

## 最终版入口

- [代码、环境和运行说明](urban/README.md)
- [最终实验报告](urban/final-report.md)
- [实验汇总](urban/final-results.json) · [模型调用与飞行记录](urban/evidence)
- [开放通道完整MP4](https://github.com/huhaotian00/UAV-Swarm-Search/releases/download/v5-final/qwen-open-full.mp4)
- [受限通道完整MP4](https://github.com/huhaotian00/UAV-Swarm-Search/releases/download/v5-final/qwen-restricted-full.mp4)

## 实验结果

| 场景 | 策略 | 实测覆盖 | 搜索用时（秒） |
|---|---|---:|---:|
| 开放通道 | 无支援 | 98/98 | 149.500 |
| 受限通道 | 无支援 | 97/97 | 154.281 |
| 开放通道 | 规则协同 | 98/98 | 129.969 |
| 受限通道 | 规则协同 | 97/97 | 154.484 |

每组一次，搜索用时不包含模型解析、起飞准备及降落。同一通行配置内初始路线与模型意图一致；开放配置单次对照搜索用时减少13.1%。详细设置与局限见报告。

## 系统展示

![开放通道候选方案比较](urban/open-decision.jpg)

![受限通道候选方案比较](urban/closed-decision.jpg)

## 历史版本

版本1至版本4的课程提交链接见[最终报告的版本迭代表](urban/final-report.md#四版本迭代与历史提交)，项目历史提交和版本标签保留对应源码。
