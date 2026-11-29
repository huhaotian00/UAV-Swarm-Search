# 第三阶段 LLM 任务规划

规划器把文本任务转成优先条带、可用模拟机编号和扫掠约束。模型只产生意图，坐标和航点由第一阶段已有规则生成。R1、R2、R3 按 Y 从小到大排列，每条带 8 个网格。优先条带先分配。三机固定场景使用分配顺序安排分时起飞，之后各条带并行搜索。扫掠方向改变每条扫掠线的先后方向，容量限制作用于整条带分配。

## 本机模型

本机验证使用 DeepSeek-R1-Distill-Qwen-1.5B Q8_0 与 llama.cpp b12843 的 Windows CPU 构建。服务只监听 127.0.0.1:8080，使用 OpenAI 兼容结构化输出接口。没有外部 API 密钥要求。也可使用支持同一接口及 JSON Schema 的其他本机服务。

本机模型文件 SHA-256 为 F3C5D795C61C3AA8B3CCCF9B1C1CB7FF7DA652ADF88E2E9CF2AED8F82162CA90。使用相同便携版可通过以下参数启动服务，模型路径由运行者选择。

~~~powershell
& $LlamaServer -m $ModelFile --alias stage3-local --host 127.0.0.1 --port 8080 -c 2048 -t 6 --reasoning off
~~~

~~~powershell
$Python = 'E:\UAV_Simulation\envs\airsim312\python.exe'
$ModelVersion = 'DeepSeek-R1-Distill-Qwen-1.5B Q8_0 via llama.cpp b12843'
& $Python -I .\stage3\planner.py --task-file .\stage3\normal.txt --model-version $ModelVersion --output .\stage3\output\normal
& $Python -I .\stage3\planner.py --task-file .\stage3\priority.txt --model-version $ModelVersion --output .\stage3\output\priority
& $Python -I .\stage3\planner.py --replay .\stage3\samples\priority.json --output .\stage3\output\replay
& $Python -I .\stage3\verify_planner.py
~~~

每次使用新输出目录。planning-log.json 保存任务输入、请求和返回的模型标识、可选检查点版本、原始模型内容、耗时、校验后的意图、分配结果和失败原因。合法在线响应另存为 validated-sample.json。回放重新验证意图和搜索配置的 SHA-256，直接生成航点，不访问服务。样例中只使用合成课程任务。

本地校验拒绝未知字段、非法或重复的区域和无人机编号、超范围约束、无法覆盖的容量、航点重复或缺失。响应非法、连接失败或超过请求期限时，退回固定的三机均分演示基线，并在日志明确标识。该默认回退只针对固定的仿真演示。带不可用飞机等现场约束的任务，需要先查看校验日志与结果。

## 在 Blocks 使用规划

~~~powershell
.\baseline\run.ps1 -Python $Python -BlocksExe $BlocksExe -Mode Swarm -PlanPath .\stage3\output\priority\plan.json -Output .\baseline\output\llm-priority
~~~

现有 Blocks 启动配置要求三机均在线、各自保留原条带。其他可用机组合可生成并离线校验航点，但会被该启动入口拒绝。这样可以在规划侧验证少机覆盖，同时保持目前已实测的仿真分区和起飞点约束。对照实验应使用同一通信配置，并记录逐机起飞顺序、目标发现时刻和实际覆盖。


## 本机验收

已核对 samples/normal.json 与 samples/priority.json 的任务语义。两者来自真实本机推理，分别保存了早期普通输入和调整提示后的中文优先输入。先前出现过输出截断，以及新版提示下模型误将「无优先区域」填成全部优先，均保留实际失败证据。当前代码对独立陈述的明确无优先要求作额外一致性检查，复测触发规则回退。其他自然语言歧义仍需人工核对。

普通样例回放的航点与第二阶段两次规则对照完全一致。R3 优先样例离线回放生成相同航点，其正常与丢包两次 Blocks 运行由 Drone3 先起飞，均覆盖 24/24 网格、发现 3/3 模拟目标。output/comparison.csv 与 output/coverage-comparison.svg 汇总现有四组各一次运行，只作功能对照。
