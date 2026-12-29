# 菇智未来软件交付说明

## 源码和版本

原工作区版本 `8fa84fcb4d20ed38e3d43b062c5d71aa032e22b3`（2026-12-09），另含 `start.py`、`start-mobile.py`、`启动移动端.cmd`。比赛最终版本待提交人确认。交付副本改为随机生成初始管理员密码，演示登录用隐藏输入，远程配置示例留空。原工作区未改动。

| 模块 | 入口与依赖 |
| --- | --- |
| 服务端 | [app/__main__.py](app/__main__.py)，Python 3.12、uv、NiceGUI、FastAPI、SQLAlchemy、Alembic、MySQL 8.4，见 [pyproject.toml](pyproject.toml) 和 [uv.lock](uv.lock) |
| 电脑端 | [desktop](desktop)，Vue 3.5.13、Element Plus 2.9.3、Vite 5.4.14 |
| 移动端 | [mobile](mobile)，uni-app 3.0.0-5030420261029002、Vue 3.4.21、Vite 5.2.8，交付 H5 |
| AI | [视觉推理](app/vision.py)、[标注](app/annotation.py)、[训练](app/model_training.py)、[知识检索](app/knowledge.py)、[助手](app/planting_agent.py) |
| 设备 | [HTTP](app/api.py)、[MQTT](app/mqtt_gateway.py)、[摄像头](app/camera_ingress.py)、[模拟终端](scripts/iot_terminal.py) |

## 安装和本机启动

使用 Windows x64，源码放到可写目录，预留至少 8 GB。以下命令从 `software` 目录的 CMD 运行。首次安装需要联网。脚本可准备 Python 3.12、uv、Node.js 22.16.0 和 MySQL 8.4.5。

1. 运行 `scripts\setup.cmd -SkipEmbedding`。完成后应有 `desktop/dist/index.html`、`mobile/dist/build/h5/index.html` 和 `runtime/login.local.txt`。需要本地向量模型时可去掉该参数。初始化会建立演示批次，MySQL 默认端口 13306。
2. 在自动生成的 `runtime/config.json` 中合并下方字段，保留安装生成的其他值。独立演示时关闭摄像头免凭据入口。首次登录信息只在本机读取，勿上传或转发。
3. 运行 `.venv\Scripts\python.exe scripts\manage.py start`，再运行 `scripts\doctor.cmd`。确认 `database` 为 `ready`。检查[电脑端](http://127.0.0.1:8088/desktop/)和[手机 H5](http://127.0.0.1:8088/mobile/)。移动端也可双击 `启动移动端.cmd`。
4. 用 `scripts\stop.cmd` 停止。若端口占用，先确认实例归属，检查 `runtime/logs`，不要清空数据库。原有 `scripts\start.cmd` 和 `start-lan.cmd` 会尝试切换无线网络和设置静态 IP，只适用于已确认网络配置的种植架工位。

```json
{
  "web_host": "127.0.0.1",
  "web_port": 8088,
  "mqtt_enabled": false,
  "camera_receiver_enabled": false,
  "agent_enabled": false
}
```

数据库密码、存储密钥和设备共享令牌由安装程序生成。模型服务地址、名称和访问密钥由管理员通过获批服务取得，仅保存在本机。可参考[默认配置](app/config.py)和[远程工位示例](scripts/ai-live-remote.example.json)。

## 模型和数据

- 演示数据由 [demo_seed.py](app/demo_seed.py) 生成。[知识样例](knowledge_samples)供检索测试，跳过向量模型时可降级为关键词检索。演示脚本可能回放排练记录，应查看终端提示。
- 原项目三类试训版本 `yolo11s-batch30-20261123` 的 `best.onnx`、`best.pt` 应放在 `models/yolo11s-batch30-20261123/`。按 green_mold、cap_rot、enoki 顺序登记。五类标注能力不代表已有五类权重。训练底座为 Ultralytics 官方 assets v8.3.0 的 `models/pretrained/yolo11s.pt`，训练还需 vision 可选依赖。试训主要使用合成样本，真实精度待验收。
- 可选助手使用 Ollama 和 Qwen3 4B。模型、训练集、白玉菇知识文档和离线安装包未随仓库提供。正式飞书位置、数据权属及模型再分发许可待 AI 和项目负责人确认。依赖以各自上游许可证为准。

## 设备接口

[完整协议](docs/hardware-api.md)列出字段、范围、去重和超时规则。HTTP 控制器用 `X-Device-Token`，向 `POST /api/devices/telemetry` 上报，轮询 `GET /api/devices/{device_id}/commands`，向 `POST /api/devices/{device_id}/ack` 回传命令编号和成功或失败状态。过期采样不触发自动控制，执行失败附原因。

MQTT 默认关闭，内置服务默认地址为 `127.0.0.1:18883`，设备按 `enoki/v1/{org}/{device}/` 下的 telemetry、commands、ack 主题通信。摄像头可用带设备凭据的 `/api/cameras/{code}/frame`。原版默认开启的 500 端口 `/snapshot` 无需凭据，只可在隔离网段使用。真实补光指令、引脚、板卡和接线待硬件人员确认。

## 验证与缺项

2026-12-29，Windows x64，Python 3.12.9、uv 0.11.7、Node.js 24.15.0、MySQL 8.4.5。复用本机 Python 环境和移动端依赖，电脑端执行 npm ci。未测试全新电脑从零下载安装。

| 检查 | 实测结果 |
| --- | --- |
| desktop 下 npm test、npm run build | 26 项通过，生产构建成功，有大包提示 |
| mobile 下 npm test、npm run build:h5 | 180 项通过，H5 构建成功 |
| scripts/manage.py 的 setup、start、doctor、stop | 独立 MySQL 23306、Web 18088，关闭摄像头接收，数据库 ready，两端首页 HTTP 200。进程已退出，但停止回调缺少 time 导入，日志报 NameError |
| 初始化后 python -m pytest tests -q | 195 项通过，7 项失败，3 项跳过。未加载正式模型 |

[MQTT 测试](tests/test_mqtt_gateway.py)的两项回执演示调用了原版空文件 `scripts/show_iot.py`。[包装溯源测试](tests/test_product_trace.py)的五项用例引用当前模块没有的 block2 或 require_scope。请软件负责人核对演示脚本和测试适用版本。硬件联调、接收人复现、模型效果、App 真机及白玉菇专项验证待安排。
