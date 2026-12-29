import json
import time
from types import SimpleNamespace

from scripts.iot_terminal import MqttTerminal, SimulatedAdapter


class Adapter:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def set_fan(self, duty):
        self.calls.append(duty)
        if self.fail:
            raise RuntimeError('设备反馈失败')
        return '已检查风机反馈'


def command(terminal, **changes):
    payload = {'command_id': 'cmd-1', 'device': 'fan', 'action': 'duty',
               'params': {'duty': 70}, 'expires_at': time.time() + 10} | changes
    terminal._on_message(None, None, SimpleNamespace(payload=json.dumps(payload).encode()))


def make_terminal(adapter):
    terminal = MqttTerminal('localhost', 18883, 'org', 'controller', 'secret', adapter)
    sent = []
    terminal._publish = lambda name, payload: sent.append((name, payload.copy()))
    return terminal, sent


def test_fan_receipt_only_after_adapter_and_duplicate_not_executed():
    adapter = Adapter()
    terminal, sent = make_terminal(adapter)
    command(terminal)
    command(terminal)
    assert adapter.calls == [70]
    assert [row[1]['status'] for row in sent] == ['succeeded', 'succeeded']


def test_expired_and_failed_hardware_never_return_success():
    adapter = Adapter(fail=True)
    terminal, sent = make_terminal(adapter)
    command(terminal, expires_at=time.time() - 1)
    command(terminal, command_id='cmd-2')
    assert adapter.calls == [70]
    assert [row[1]['status'] for row in sent] == ['failed', 'failed']


def test_other_devices_do_not_execute_as_fan():
    adapter = Adapter()
    terminal, sent = make_terminal(adapter)
    command(terminal, device='light')
    assert not adapter.calls
    assert sent[0][1]['status'] == 'failed'


class LightAdapter(Adapter):
    def set_light(self, duty):
        self.calls.append(('light', duty))
        return f'已检查补光灯反馈 {duty}%'


def test_light_duty_uses_adapter_and_adapter_without_light_fails():
    adapter = LightAdapter()
    terminal, sent = make_terminal(adapter)
    command(terminal, device='light')
    assert adapter.calls == [('light', 70)]
    assert sent[0][1]['status'] == 'succeeded'
    plain, sent2 = make_terminal(Adapter())
    command(plain, device='light', command_id='cmd-9')
    assert not plain.adapter.calls and sent2[0][1]['status'] == 'failed'


def test_simulated_adapter_light_raises_lux_for_closed_loop():
    adapter = SimulatedAdapter(co2=900, lux=20)
    assert adapter.read_metrics()['lux'] == 20
    adapter.set_light(70)
    assert adapter.read_metrics()['lux'] == 7020
    assert adapter.set_light(0).endswith('无实物动作')
