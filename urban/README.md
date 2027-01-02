# 城市街区协同搜索与真实模型任务解析

系统采用Qwen2.5-VL-3B-Instruct（Q4_K_M量化），部署于P600机载计算机，使用llama.cpp提供推理服务；仿真与Web控制台运行于Windows、Python3.12和AirSim Blocks1.8.1。依赖见requirements.txt。模型权重和Blocks均不随源码打包。

## 连接

```powershell
ssh -N -L 127.0.0.1:18081:127.0.0.1:18080 <user>@<P600-IP>
$model=(Invoke-RestMethod http://127.0.0.1:18081/v1/models).data[0].id
$task='三架无人机全部参与城市街区搜索。优先协调R2-南区；执行顺序为先完成主街区，再搜索邻接街区。Drone2速度为1.0米/秒，Drone1和Drone3速度为1.35米/秒。避开所有已知障碍，交接时双方航线必须互斥。'
```

首条SSH命令需在独立终端保持运行；其余命令在另一终端执行。配置模型服务后，可按以下步骤运行四组实验。

## 四组完整实验

```powershell
python urban_demo.py "$env:AIRSIM_BLOCKS_EXE" runs/open-none --extension --extension-last --remote-model $model --task $task --assist-mode none --donor-speed 1 --helper-speed 1.35 --exit-when-done
python calibrate_time.py runs/open-none time-calibration.json
python urban_demo.py "$env:AIRSIM_BLOCKS_EXE" runs/closed-none --extension --extension-last --close-short --remote-model $model --task $task --assist-mode none --donor-speed 1 --helper-speed 1.35 --exit-when-done
python urban_demo.py "$env:AIRSIM_BLOCKS_EXE" runs/open-gain --extension --extension-last --remote-model $model --task $task --assist-mode gain --time-calibration time-calibration.json --donor-speed 1 --helper-speed 1.35 --open --exit-when-done
python urban_demo.py "$env:AIRSIM_BLOCKS_EXE" runs/closed-gain --extension --extension-last --close-short --remote-model $model --task $task --assist-mode gain --time-calibration time-calibration.json --donor-speed 1 --helper-speed 1.35 --open --exit-when-done
```

输出目录必须不存在。最终实验明细与本轮模型原始输入输出位于evidence，汇总见final-results.json。时间系数由本轮open-none校准，不代表独立泛化精度。每组一次，候选规则不保证全局最优。LLM输出高层意图，本地算法生成路线，仿真采集覆盖和性能数值。

## 报告与演示

[最终实验报告](final-report.md) · [实验汇总](final-results.json)

[开放通道完整MP4](https://github.com/huhaotian00/UAV-Swarm-Search/releases/download/v5-final/qwen-open-full.mp4) · [受限通道完整MP4](https://github.com/huhaotian00/UAV-Swarm-Search/releases/download/v5-final/qwen-restricted-full.mp4)
