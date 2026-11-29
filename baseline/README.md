# 基于LLM的无人机集群协同区域搜索系统

本阶段提供矩形区域等宽划分、独立往返式航点和 AirSim Blocks 单机验证。三机配置用于环境冒烟测试，三机路线执行将在后续阶段接入。

## 环境复现

使用 Windows x64、独立 Python 3.12.16 和官方 [AirSim Blocks v1.8.1 Windows 预编译场景](https://github.com/microsoft/AirSim/releases/tag/v1.8.1-windows)。解压后选用内部的 Blocks\Binaries\Win64\Blocks.exe。先安装构建工具和依赖，再关闭构建隔离安装 AirSim 1.8.1。AirSim 在构建阶段会导入其运行依赖。

~~~powershell
$Python = 'E:\UAV_Simulation\envs\airsim312\python.exe'
$BlocksExe = 'E:\UAV_Simulation\Blocks\Blocks\WindowsNoEditor\Blocks\Binaries\Win64\Blocks.exe'
$env:PIP_CONFIG_FILE = 'nul'
& $Python -I -m pip --isolated install --index-url https://pypi.org/simple setuptools wheel
Get-Content requirements.txt | Where-Object { $_ -notmatch '^airsim==' } |
    ForEach-Object { & $Python -I -m pip --isolated install --index-url https://pypi.org/simple $_; if ($LASTEXITCODE) { throw "Dependency install failed: $_" } }
& $Python -I -m pip --isolated install --index-url https://pypi.org/simple --no-build-isolation -r requirements.txt
& $Python -I -m pip check
~~~

如需从干净环境验收，可用基础解释器创建独立 venv，并通过基础环境的 pip 给 venv 安装构建工具。随后把前述命令中的 Python 路径指向新 venv。

~~~powershell
$BasePython = 'E:\UAV_Simulation\envs\airsim312\python.exe'
$Verify = 'E:\UAV_Simulation\baseline-clean'
& $BasePython -I -m venv --without-pip $Verify
$Python = Join-Path $Verify 'Scripts\python.exe'
& $BasePython -I -m pip --python $Python --isolated install --index-url https://pypi.org/simple pip setuptools wheel
~~~

## 运行与验收

在此目录执行，按本机布局设置以上两个路径。

~~~powershell
& $Python -I .\plan.py
.\run.ps1 -Python $Python -BlocksExe $BlocksExe
.\run.ps1 -Python $Python -BlocksExe $BlocksExe -Mode Smoke1
.\run.ps1 -Python $Python -BlocksExe $BlocksExe -Mode Smoke3
& $Python -I .\verify.py .\output
~~~

默认矩形相对 Drone1 的起飞点，AirSim NED 的 X 向北、Y 向东、Z 向下。区域为 X 0–4 米、Y 0–6 米，采用 1 米网格，沿 Y 等分为三个条带。每机规划 8 个网格中心，相邻航道反向扫描。离线入口核查 24 个网格中心均恰好分配一次，输出 plan.json 和 plan.svg。SVG 的 X 向下、Y 向右，数字表示该架无人机的访问顺序。

Route 模式启动单机，执行 Drone1 的两条短扫描线和一次折返。它要求每个航点在 0.23 米内达到，检查航点巡行期间的碰撞状态，并以降落 RPC 成功、相对起飞高度误差不超过 0.15 米、速度不超过 0.1 米/秒判定降落。CSV 包含相对位置、速度、航点编号、碰撞和 landed_state。SimpleFlight 可能在机体落稳后继续报告 Flying，该原始值保留在 CSV。输出默认写到 output/，包含场景日志。可通过 -Output 指定另一目录。

当前离线覆盖指的是网格中心分配完整性。单机实跑只验证 Drone1 的条带，另外两个条带仍需后续仿真验证。
 
## 第一阶段验收记录

- 默认规划实测为 3 个条带，各 8 个网格，合计 24 个不同网格。
- Blocks 内单机完成 8/8 航点，最大水平误差 0.2295 米以内，起飞到结束的日志跨度 27.218 秒。结束时相对起飞高度 0.0002 米，速度 0.00 米/秒。
- 起飞后的巡行采样没有碰撞标志。起飞前和最终接地采样各有一次 collision=True；现有布尔值不能区分接地与其他接触事件，因此只对巡行段做无碰撞验收。
- 结束时 landed_state 仍为 1（Flying），保留原值并以运动遥测验证已落稳。
- 仿真细节见 output/trace.csv，离线规划见 output/plan.json 和 output/plan.svg。
- 新入口 Smoke1 和 Smoke3 均已本机复测通过，客户端与服务端 RPC 版本均为 1。

- 干净 venv 重装固定依赖后 pip check 通过，同一入口再次完成 8/8 航点，用时 27.203 秒，最大水平误差 0.2296 米，飞行段碰撞标志为零。AirSim 1.8.1 源码包另做了禁用缓存构建，成功生成 wheel。干净环境的计划、航点图及轨迹保存在 output/clean-verification/。

## 第二阶段 三机搜索闭环

~~~powershell
foreach ($Profile in 'normal','lossy','pause') {
    .\run.ps1 -Python $Python -BlocksExe $BlocksExe -Mode Swarm -Profile $Profile -Output ".\output\swarm-$Profile"
    Start-Sleep -Seconds 2
}
& $Python -I .\verify_swarm.py .\output\swarm-normal .\output\swarm-lossy .\output\swarm-pause
~~~

Blocks 用 settings-search.json 把三架模拟飞机放在各自条带的第一个网格中心。执行器分别持有各机的航点队列、出生坐标和条带边界，协调循环统一读取位置并检查间距。起飞和降落逐机执行，等待期间保持定高。搜索期间每约 0.25 秒读取位置，检查当前与预测的条带边界，以及机间三维距离。触发后冻结平移指令，记录暂停，条件解除后允许继续。正常阈值为 1.0 米，pause 验收把阈值提高至 2.2 米，用约 2 米的实际间距安全触发暂停并受控降落。该闭环适用于当前开阔区域及其配置。

lossy 使用种子 4104、20% 配置丢包概率及 1–5 个逻辑周期延迟。通信只模拟飞机之间的进度广播，已分配的路线仍由各机独立执行。messages.csv 保存单调序号、发送方、接收方、发送和到达周期、成功、丢弃和过期状态。固定种子让相同发送序列可回放；实际运动耗时与总发送数量可能波动。normal 的模拟链路采用零延迟、零丢包。

coverage.csv 记录从遥测位置计算的实际覆盖网格。trajectory.csv 按飞机记录搜索位置及降落遥测。events.csv 单独记录首次进入网格、首次发现固定目标、起降、暂停与恢复。目标进入 0.35 米水平半径时算一次模拟发现。搜索阶段使用起飞完成时的接触时间戳作为基线，筛出飞行期间新增的碰撞标志。summary.json 汇总每机航点数、覆盖、发现、最小间距和降落遥测，也保留 AirSim 的原始降落标志。

### 第二阶段本机验收结果

normal 和 lossy 均完成每机 8/8 航点、覆盖 24/24 网格、发现 3/3 模拟目标。搜索段新增碰撞标志为零，采样最小机间距约 2.00 米。lossy 共模拟 78 条消息，60 条到达、18 条丢弃。pause 用 2.2 米验收阈值触发悬停，随后分时降落。三类记录均通过 verify_swarm.py，输出目录内的 coverage.svg 叠加实测轨迹与覆盖网格，可用 render_coverage.py 重建。实际恢复分支及复杂障碍场景留待专项测试。
