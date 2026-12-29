# 设备与硬件对接接口

Web `/api/docs` 可查看完整 OpenAPI。默认监听 127.0.0.1；局域网监听、设备密钥分发和防火墙由实际接入阶段配置，不擅自暴露公网。所有接口的校验/去重/幂等规则 HTTP 与 MQTT 共享。

## 通用约定

- 时间戳一律 Unix 秒；温度℃（-40~80）、湿度%RH（0~100）、CO₂ ppm（0~10000）、光照 Lux（0~20000）；0 值是有效读数。
- `message_id` 全局幂等：重复消息只保留一条记录；过期（>20s）/未来采样标记 STALE/FUTURE，不驱动自动控制。
- 来源标记：simulated/replay/device/manual；病害结果另有 demo/model/device/manual 来源，统计分开计数。
- 风险等级由提供方标注（risk_source=terminal/model/manual），平台不用置信度换算风险。

## 1. HTTP 通道（保留，向后兼容）

1. 登录管理员，创建 `source=device` 批次（创建时可指定 `org_id`/`room_id`）。
2. `POST /api/devices/bind`（JSON：`device_id`、`batch_id`）。一个批次绑定一个控制器（摄像头可另绑），控制器负责该批次全部执行器。设备也可先在「设备与组织」页登记（返回一次性 `secret`），再绑定。
3. 控制器上报 `POST /api/devices/telemetry`，Header `X-Device-Token` 为部署级共享凭据（`runtime/config.json`，勿打印/入 Git）。JSON 示例：

```json
{"batch_id":1,"device_id":"controller-001","message_id":"unique-message-id","captured_at":1795100000.0,"metrics":{"temperature":15,"humidity":85,"co2":900,"lux":0}}
```

4. `GET /api/devices/{device_id}/commands` 获取未过期命令；`POST /api/devices/{device_id}/ack` 回执（`command_id`、`status` succeeded/failed、`note`）。重复/迟到回执幂等，不改写已结束命令。

## 2. 设备级凭据（新接口统一要求）

新的设备侧接口（病害结果推送、摄像头快照）**不再接受共享 Token**，必须提供单设备凭据：

```
X-Device-Id: <设备编号>
X-Device-Token: <登记时返回的secret>
```

凭据与设备绑定，泄露不影响其他组织/设备；可在管理页轮换（旧凭据立即失效）。`secret` 仅在登记（`POST /api/devices`、`POST /api/cameras`）和轮换（`POST /api/devices/{code}/secret`）响应中完整返回一次；`GET /api/devices`、`GET /api/cameras` 及设备/摄像头编辑响应一律不含 `secret`。设备和摄像头列表视图带 `org_name`/`room_name` 解析字段。

### 2.1 设备与摄像头的归档/退役（2026-12-03）

设备和摄像头沿用组织/批次的软归档模式，不提供物理删除；历史遥测、命令、事件与设备事件记录完整保留。

- 归档：`PATCH /api/devices/{device_code}`（body `{"archived":true}`）或摄像头专用 `PATCH /api/cameras/{code}`。已绑定批次的设备**拒绝归档**（409），须先解绑——不自动解绑，避免误操作中断在用链路。
- 归档效果：退出 `GET /api/devices`、`GET /api/cameras` 默认列表及所有绑定/分配下拉；`GET /api/devices?include_archived=true`、`GET /api/cameras?include_archived=true` 可查看含归档项的完整列表。归档后设备心跳/快照推送/预览/票据按 404 拒绝，密钥轮换返回 409。
- 恢复：`{"archived":false}` 恢复后重新可用；历史记录不受影响；登记同编号设备返回 409（提示编号已归档，可恢复使用）。
- 摄像头编辑：`PATCH /api/cameras/{code}` 支持 `name`、`org_id`、`room_id`、`interval_s`（1~60）与 `archived`。

菌房归档同日补齐：`PATCH /api/rooms/{room_id}` 支持 `archived`，菌房下仍有**活跃**批次时拒绝归档（409）；组织归档同样只检查活跃批次，已归档批次不再阻塞组织退役。

## 3. MQTT 通道（v1）

现场 CO2 与风机端到端演示、Python 设备端适配器及模拟操作见 [终端适配器](../scripts/iot_terminal.py)。实物驱动需按最终传感器和执行器协议实现；软件模拟的 MQTT 遥测在当前平台来源字段仍为 device，须使用专用测试设备并明确说明。

- Broker：平台进程内置 amqtt，默认 `127.0.0.1:18883`（`runtime/config.json` 的 `mqtt_host`/`mqtt_port`/`mqtt_enabled`，默认关闭需显式开启）。
- 认证：CONNECT 用户名=设备编号，密码=设备 `secret`；内部桥接客户端用 `enoki-internal` + storage_secret。
- 主题（版本化，按设备隔离，ACL 限制设备只能访问自己的前缀）：

| 主题 | 方向 | QoS | 说明 |
| --- | --- | --- | --- |
| `enoki/v1/{org}/{device}/telemetry` | 设备→平台 | 1 | 载荷 `{"message_id","captured_at","metrics":{temperature,humidity,co2,lux}}`；批次由绑定关系决定，禁止 retain |
| `enoki/v1/{org}/{device}/heartbeat` | 设备→平台 | 0/1 | 心跳，更新在线状态（60 秒无消息判离线） |
| `enoki/v1/{org}/{device}/status` | 设备→平台 | 1 | 在线状态；遗嘱（LWT）载荷 `{"online":false}` 触发离线并作废未完成命令 |
| `enoki/v1/{org}/{device}/commands` | 平台→设备 | 1 | 载荷 `{"command_id","device","action","params","unit","value","expires_at","issued_at","reason"}`；**禁止 retain**，避免旧命令重放 |
| `enoki/v1/{org}/{device}/ack` | 设备→平台 | 1 | 载荷 `{"command_id","status","note"}`，与 HTTP ack 同义 |

- 重连：设备侧建议指数退避重连；QoS1 + message_id 幂等保证重发不重复入库。
- 模拟设备：`python scripts/sim_device_mqtt.py --device <编号> --secret <secret> --org <org>`（每秒上报，自动回执）。

## 4. 控制 v2 指令契约（HTTP 与 MQTT 载荷一致）

| 设备 | action | 参数（单位/范围） |
| --- | --- | --- |
| fan / light | `duty` | `duty` 0~100（PWM 占空比 %） |
| humidifier | `on` / `off` / `auto` | auto 附 `target_humidity` 60~95（%RH） |
| rgb | `config` | `brightness` 0~100、`color` #RRGGBB、`program` solid/breath/flow/off |
| base | `move` | `angle` 0~360（1.8° 步距整数倍，定位 ±0.09°）、`direction` cw/ccw、`speed` 1~90（°/s）；另有 `stop`、`home` |
| cooler | `target` | `target` 5~35（℃） |

指令有效期 15 秒；手动模式才可下发（规则引擎自动指令除外）；同一设备同时仅一条待执行命令；模式/场景/配方/阶段变更作废旧命令。执行状态以设备回执为准，平台记录发出/接收/完成，不用 HTTP 响应时间替代整机响应。

## 5. 病害结果接入（无需权重即可演示）

- 平台侧：`POST /api/batches/{id}/disease-events`（multipart：`file` 图片 + `message_id` + `disease_code` + `detection_time?` + `risk_level` + `risk_source` + `source` + `device_code?` + `boxes?` JSON）。
- 终端侧：`POST /api/devices/{device_code}/disease-events`（设备级凭据；批次取绑定关系，来源固定 device）。
- 类别映射：`GET/PUT /api/disease-codes`（预置 green_mold 绿霉菌、cap_rot 菌盖腐烂、black_spot 黑斑病、pest 虫害区域；管理员可维护）。
- `boxes` 为 YOLO 归一化格式 `[x1,y1,x2,y2]`+可选 label/confidence；识别框仅作展示，不代表识别精度。
- 摄像头：`POST /api/cameras`（登记）→ `PATCH /api/cameras/{code}`（编辑名称/组织/菌房/推送间隔/归档，见 §2.1）→ `POST /api/cameras/{code}/frame`（快照推送，可附病害字段）→ `GET /api/cameras/{code}/preview`、`GET /api/cameras/{code}/stream-ticket`（签名票据，30 分钟）→ `GET /api/cameras/{code}/stream`（MJPEG：每 0.3 秒检测新快照，仅在设备推了新图时送一帧，单次连接最长 30 分钟，播放器需重新取票续接）。选定图传协议为 HTTP 快照推送为主、MJPEG 预览为辅。

## 6. 待硬件协作确认

温控执行设备与闭环职责、RGB 程序格式细化、底座限位、摄像头批量取帧频率、MQTT TLS/局域网拓扑。软件侧以可配置参数先行，不声称支持未确认的实物能力。

## 7. 硬件联调中心（2026-11-30）

电脑端「硬件联调中心」对应 `/api/hardware/*`，复用当前批次、设备台账、遥测和命令，不建立第二套设备数据链。

- `GET /api/hardware/workbench?batch_id=`：返回批次来源、最新遥测、设备（移除密钥）、最近命令、模拟会话、MQTT 运行状态和实物联调清单。
- `GET /api/hardware/rs485/request`：生成地址 `0x03`、功能码 `0x03`、起始 `0x0000`、数量 `5` 的 8 字节请求帧及 CRC16。
- `POST /api/hardware/rs485/parse`：校验 15 字节响应帧的地址、功能码、字节数、CRC16 和量程，返回温湿度、CO₂、光照或错误分类。该接口只验证帧，不读取实物串口。
- `POST /api/hardware/simulations`：仅模拟批次可用，场景为 `normal/high_co2/stale/no_data/ack_fault`。前四项写入明确标记 `simulated` 的遥测和 `hardware_session`；`ack_fault` 只记录主题不一致的模拟排查证据，不创建或执行真实命令。

实物到位后，RS485 驱动仍在 ESP32-S3/终端适配器实现，平台继续通过既有 HTTP/MQTT 接口接收有效样本和回执；模拟会话不能作为实物精度、执行动作或控制响应验收证据。

## 8. ESP32 分区控制与 P4 照片（2026-12-02）

ESP32 在 `enoki/v1/{org}/{device}/commands` 接收所有执行指令。主题中的 `{device}` 是控制器编号，载荷中的 `device` 是执行器编号。命令使用 QoS 1、`retain=false`，每个执行器分别跟踪回执。

| 载荷 `device` | `action` | `params` |
| --- | --- | --- |
| `light_upper` / `light_lower` | `set` | `enabled` 布尔值、`color` 为 `white/red/blue/mixed`、`brightness` 为 0–100 的整数 |
| `fan_upper` / `fan_lower` | `on` / `off` | `{}` |
| `irrigation` | `on` / `off` | `{}` |

上排灯开启为蓝色、亮度 40% 时使用以下指令字段。完整载荷还包括 §3 定义的命令编号和有效期。

```json
{"device":"light_upper","action":"set","params":{"enabled":true,"color":"blue","brightness":40}}
```

固件执行成功后在 `ack` 主题发送 `{"command_id":"<收到的ID>","status":"succeeded"}`，失败时发送 `failed` 和 `note`。固件须忽略过期命令，重复 `command_id` 复用执行结果。四项传感器沿用 §3 遥测结构。电脑端在「告警与控制 → 结构化控制」操作，批次须为手动模式且过去 20 秒内有有效采样。`mixed` 的通道组合由固件定义。

管理员在右上角「系统配置 → EMQX 与照片接收」填写 P4 可访问的服务地址。路径别名 `workshop` 会生成 `/api/camera-ingress/workshop/{code}`，标准路径 `/api/cameras/{code}/frame` 仍可使用。在「病虫害事件 → 摄像头」登记设备并复制地址到 P4。设备上传使用 `X-Device-Id` 和 `X-Device-Token`，上传请求可直接发送 `Content-Type: image/jpeg` 的 JPEG 数据，或使用 multipart 字段 `file`。图片限制为 10 MiB、1600 万像素。新上传的普通快照保留最新及上一次图片，病害事件图片继续归档。

```cmd
curl.exe -X POST "http://192.168.1.20:8088/api/camera-ingress/workshop/P4-01" -H "X-Device-Id: P4-01" -H "X-Device-Token: CAMERA_TOKEN" -H "Content-Type: image/jpeg" --data-binary "@frame.jpg"
```

### 8.1 平台内置 500 接收端（2026-12-08，免人工拉起）

ESP32-P4 固件不带凭据，只把 JPEG 推到 `http://<平台机>:500/snapshot`。该监听已内置到平台进程（`app/camera_ingress.py`），随 `scripts/start.cmd` 自动启停，不需要再运行 `scripts/start-p4.cmd`，也不再需要 `runtime/p4-token.txt`：平台启动即可接收，摄像头断网后重新推图即自动恢复，重启平台同样无需人工干预。

```cmd
curl.exe -X POST "http://192.168.32.101:500/snapshot" -H "Content-Type: image/jpeg" --data-binary "@frame.jpg"
```

- 编号取 `X-Device-Id`，不带该头时归到 `camera_ingress_code`（默认 `ESP32-P4`）。台账里没有的编号会自动建档（`registered_by=lan-ingress`，组织/菌房为空，可在「病虫害事件 → 摄像头」补位置与推送间隔）。
- 免凭据入口只写入快照；病害事件仍须走 §5 的 `/api/cameras/{code}/frame` 并携带 `X-Device-Token`，该路由不会因为编号存在就自动建档。
- 校验：JPEG 魔数 + `image/jpeg`、单帧 ≤4 MiB、像素 ≤1600 万；`latest` 仍保留最新与上一张普通快照。
- 配置在 `runtime/config.json`：`camera_receiver_enabled`（`false` 即关闭）、`camera_receiver_port`（默认 500）、`camera_receiver_host`、`camera_ingress_code`。端口被占用时平台继续运行并在状态里给出原因。
- 排查：`GET /api/cameras/receiver`（登录）返回是否监听、端口、已收/拒收帧数、最近推送来源与事件、以及摄像头侧该填的 `push_url`；`GET /api/health` 带同一份 `camera_receiver`，`scripts/doctor.cmd` 直接可见。接收端自身提供 `http://<平台机>:500/` 状态页与 `/latest.jpg`。
- 该端口对可达它的局域网开放写入，只应放行给种植架网段；共用或对外网络请关闭并把固件改推带凭据的 `/api/cameras/{code}/frame`。

外部 EMQX 的网络及主题权限需由部署人员单独配置，参见 [Compose 配置](../scripts/emqx.compose.yml)。
