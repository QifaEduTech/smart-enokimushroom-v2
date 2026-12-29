"""MQTT 设备端：读取适配器、上报遥测、执行风机/补光灯 duty 指令并按结果回执。"""
import json
import math
import threading
import time
import uuid

import paho.mqtt.client as mqtt

# 设备 → 适配器方法；只有列出的设备动作会被执行，其余一律回执失败。
ACTUATORS = {'fan': 'set_fan', 'light': 'set_light'}
DEVICE_NAMES = {'fan': '风机', 'light': '补光灯'}


class SimulatedAdapter:
    """软件联调适配器；所有读数和动作都是模拟值。

    co2 与 lux 是环境基线；补光灯按占空比模拟抬升照度（每 1% 约 100 lux），
    用于演示“光照偏低→自动补光→照度恢复→停止补光”的闭环，无实物动作。
    """

    def __init__(self, co2=2500, lux=0):
        self.co2 = co2
        self.lux = lux
        self.light = 0

    def read_metrics(self):
        return {'temperature': 15.0, 'humidity': 85.0, 'co2': self.co2,
                'lux': min(20000.0, self.lux + self.light * 100)}

    def set_fan(self, duty):
        return f'模拟风机占空比 {duty}%，无实物动作'

    def set_light(self, duty):
        self.light = duty
        return f'模拟补光灯占空比 {duty}%，无实物动作'


class MqttTerminal:
    def __init__(self, host, port, org, device, secret, adapter, *, simulated=False):
        if not org or not device or any(x in org or x in device for x in ('/', '+', '#')):
            raise ValueError('组织和设备编号不能为空，也不能包含 /、+、#')
        self.host, self.port, self.device = host, port, device
        self.topic = f'enoki/v1/{org}/{device}'
        self.adapter, self.simulated = adapter, simulated
        self.ready = threading.Event()
        self.failure = None
        self.receipts = {}
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f'iot-demo-{uuid.uuid4().hex[:12]}')
        self.client.username_pw_set(device, secret)
        self.client.will_set(f'{self.topic}/status', json.dumps({'online': False}), qos=1)
        self.client.on_connect = self._on_connect
        self.client.on_subscribe = self._on_subscribe
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self.failure = f'MQTT 认证或连接失败：{reason_code}'
            self.ready.set()
            return
        result, _ = client.subscribe(f'{self.topic}/commands', qos=1)
        if result != mqtt.MQTT_ERR_SUCCESS:
            self.failure = 'MQTT 命令订阅失败'
            self.ready.set()

    def _on_subscribe(self, client, userdata, mid, reason_codes, properties):
        if any(code.is_failure for code in reason_codes):
            self.failure = 'MQTT 命令订阅被拒绝'
        self.ready.set()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        self.ready.clear()

    def _publish(self, name, payload):
        info = self.client.publish(f'{self.topic}/{name}', json.dumps(payload, ensure_ascii=False), qos=1, retain=False)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError(f'MQTT {name} 发布失败：{info.rc}')
        return info

    @staticmethod
    def _check_expiry(command):
        expiry = command.get('expires_at')
        if isinstance(expiry, bool) or not isinstance(expiry, (int, float)) or not math.isfinite(expiry) or time.time() >= expiry:
            raise ValueError('命令已过期或缺少有效期')

    def _send_receipt(self, cid, receipt):
        try:
            self._publish('ack', receipt)
            print(f"设备回执 {cid}: {receipt['status']}；{receipt['note']}", flush=True)
        except Exception as error:
            print(f'回执发送失败：{error}', flush=True)

    def _on_message(self, client, userdata, message):
        cid = None
        try:
            command = json.loads(message.payload.decode('utf-8'))
            if not isinstance(command, dict):
                return
            cid = command.get('command_id')
            if not isinstance(cid, str) or not cid:
                return

            # 现场键入 I1 开始
            # 我先查这个指令编号是否已经处理过。
            if cid in self.receipts:
                # 如果处理过，我就把原回执重新发给平台。
                self._publish('ack', self.receipts[cid])
                # 我在这里结束处理，避免设备再执行一次。
                return
            # 接着，我检查这条指令是不是 MQTT 保留消息。
            if getattr(message, 'retain', False):
                # 如果是保留指令，我就拒绝执行，避免重连时误操作。
                raise ValueError('拒绝保留消息中的控制指令')
            # 我按截止时间检查指令是否还有效。
            self._check_expiry(command)
            # 现场键入 I1 结束

            # 现场键入 I2 开始
            # 我先取出指令里的控制参数。
            params = command.get('params')
            # 我从参数中读取占空比。
            duty = params.get('duty') if isinstance(params, dict) else None
            # 我根据设备类型查找对应的控制方法。
            method = ACTUATORS.get(command.get('device'))
            # 我检查设备和动作是否属于终端支持的范围。
            if method is None or command.get('action') != 'duty':
                # 如果设备或动作不受支持，我就拒绝执行。
                raise ValueError('此终端仅支持风机/补光灯 duty 指令')
            # 我检查占空比是否为 0 到 100 的整数。
            if isinstance(duty, bool) or not isinstance(duty, int) or not 0 <= duty <= 100:
                # 参数不合规时，我返回明确的拒绝原因。
                raise ValueError('占空比必须是 0～100 的整数')
            # 发给设备之前，我记录指令编号和目标占空比。
            print(f"收到{DEVICE_NAMES[command['device']]}指令 {cid}，占空比 {duty}%", flush=True)
            # 我调用对应的硬件适配器，并读取执行结果。
            note = getattr(self.adapter, method)(duty)
            # 我检查适配器有没有返回有效的执行说明。
            if not isinstance(note, str) or not note.strip():
                # 缺少执行说明时，我把这次操作判为失败。
                raise ValueError(f'{method} 适配器未返回执行结果')
            # 收到有效反馈后，我生成原指令的成功回执。
            receipt = {'command_id': cid, 'status': 'succeeded', 'note': note[:400]}
            # 现场键入 I2 结束
        except Exception as error:
            if not isinstance(cid, str) or not cid:
                print(f'忽略无效命令：{type(error).__name__}', flush=True)
                return
            # 现场键入 I3 开始
            # 执行异常时，我按原指令编号生成失败回执。
            receipt = {
                'command_id': cid, 'status': 'failed',
                'note': f'设备执行失败：{type(error).__name__}: {error}'[:400],
            }
        # 我缓存执行结果，供重复指令直接复用。
        self.receipts[cid] = receipt
        # 最后，我通过 MQTT 把回执发回平台。
        self._send_receipt(cid, receipt)
        # 现场键入 I3 结束

    def run(self, seconds):
        if seconds <= 0:
            raise ValueError('运行时长必须大于 0')
        self.client.connect(self.host, self.port, keepalive=30)
        self.client.loop_start()
        try:
            if not self.ready.wait(10):
                raise TimeoutError('等待 MQTT 连接和订阅超时')
            if self.failure:
                raise RuntimeError(self.failure)
            print(f"设备 {self.device} 已接入；{'软件模拟' if self.simulated else '实物适配器'}", flush=True)
            self._publish('status', {'online': True})
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                if not self.ready.is_set():
                    raise ConnectionError('MQTT 连接中断，停止采样上报')
                metrics = self.adapter.read_metrics()
                if not isinstance(metrics, dict):
                    raise ValueError('传感器适配器必须返回四项指标字典')
                bounds = {'temperature': (-40, 80), 'humidity': (0, 100), 'co2': (0, 10000), 'lux': (0, 20000)}
                for key, (low, high) in bounds.items():
                    value = metrics.get(key)
                    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
                        raise ValueError(f'传感器读数无效：{key}')
                payload = {'message_id': f'iot-{uuid.uuid4().hex}', 'captured_at': time.time(), 'metrics': metrics}
                if self.simulated:
                    payload['simulated'] = True
                self._publish('telemetry', payload)
                print(f"上报 CO2 {metrics['co2']} ppm，光照 {metrics['lux']} lux，消息 {payload['message_id']}", flush=True)
                time.sleep(min(1, max(0, deadline-time.monotonic())))
        finally:
            if self.client.is_connected():
                try:
                    self._publish('status', {'online': False}).wait_for_publish(timeout=3)
                except Exception as error:
                    print(f'离线状态发送失败：{error}', flush=True)
            self.client.disconnect()
            self.client.loop_stop()
