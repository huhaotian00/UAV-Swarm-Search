# 城市街区搜索与规则协同支援

十栋建筑和三根电线杆组成搜索街区。三机起飞前生成覆盖航线，飞行中共享进度，空闲机可按规则接手队友的剩余搜索格。

## 运行

使用 Windows、Python 3.12 和已安装的 AirSim Python 客户端，依赖版本见 requirements.txt。将 AIRSIM_BLOCKS_EXE 指向 AirSim Blocks 1.8.1 的内部 Blocks.exe。以下两次运行使用相同的离线任务样例和场景配置。

```powershell
python urban_demo.py "$env:AIRSIM_BLOCKS_EXE" runs/none --replay urban-initial-rehearsal.json --assist-mode none --open --exit-when-done
python urban_demo.py "$env:AIRSIM_BLOCKS_EXE" runs/rule --replay urban-initial-rehearsal.json --assist-mode rule --open --exit-when-done
python check_handoff.py runs/rule
```

也可用 --openai-model 和 --task 代替 --replay，在线解析起飞前任务。此模式从环境读取 OPENAI_API_KEY。课程演示使用离线任务样例。

## 结果

comparison.json 保存双组实测结果，handoff-verification.json 记录规则支援核验，urban-results.html 可离线打开查看覆盖轨迹与交接时间线。
