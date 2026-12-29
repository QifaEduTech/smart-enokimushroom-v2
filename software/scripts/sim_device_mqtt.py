"""Simulated MQTT terminal: publishes telemetry every second and answers commands.

Usage (after the platform is running with mqtt_enabled=true):
  .venv/Scripts/python.exe scripts/sim_device_mqtt.py --device CTRL-01 --secret <secret> [--seconds 60]

The device secret is shown once when the device is registered (admin page).
This script drives the software pipeline only; it is not real hardware.
"""
import argparse
import json
import random
import sys
import threading
import time

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))

import paho.mqtt.client as paho

TOPIC_ROOT = 'enoki/v1'

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=18883)
    parser.add_argument('--device', required=True)
    parser.add_argument('--secret', required=True)
    parser.add_argument('--org', default='none')
    parser.add_argument('--seconds', type=int, default=600)
    parser.add_argument('--base-co2', type=float, default=900.0)
    parser.add_argument('--scenario', choices=['normal', 'high_co2', 'offline_drift'], default='normal')
    args = parser.parse_args()

    org = args.org
    base = {'temperature': 22.0, 'humidity': 86.0, 'co2': args.base_co2, 'lux': 0.0}
    acked = set()
    stop = threading.Event()

    client = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=f'sim-{args.device}')
    client.username_pw_set(args.device, args.secret)
    client.will_set(f'{TOPIC_ROOT}/{org}/{args.device}/status', json.dumps({'online': False}), qos=1, retain=False)

    def on_connect(c, u, f, rc, props=None):
        print(f'[{time.strftime("%H:%M:%S")}] 已连接，订阅命令主题')
        c.subscribe(f'{TOPIC_ROOT}/{org}/{args.device}/commands', qos=1)

    def on_command(client, userdata, message):
        try:
            command = json.loads(message.payload.decode('utf-8'))
        except Exception:
            return
        print(f'[{time.strftime("%H:%M:%S")}] 收到命令 {command.get("command_id","?")[:8]} '
              f'{command.get("device")} {command.get("action")} {command.get("params")}')
        threading.Timer(0.8, lambda: ack(client, command)).start()

    def ack(client, command):
        if command.get('command_id') in acked:
            return
        acked.add(command.get('command_id'))
        client.publish(f'{TOPIC_ROOT}/{org}/{args.device}/ack',
                       json.dumps({'command_id': command.get('command_id'), 'status': 'succeeded',
                                   'note': '模拟终端执行完成（软件回执，非实物）'}, ensure_ascii=False), qos=1)

    client.on_connect = on_connect
    client.on_message = on_command
    client.connect(args.host, args.port, keepalive=30)
    client.loop_start()
    client.publish(f'{TOPIC_ROOT}/{org}/{args.device}/status', json.dumps({'online': True}), qos=1)
    print(f'模拟终端 {args.device} 开始每秒上报（场景 {args.scenario}，{args.seconds} 秒）')

    start = time.time()
    sent = 0
    try:
        while time.time()-start < args.seconds and not stop.is_set():
            drift = (time.time()-start)/args.seconds
            metrics = dict(base)
            if args.scenario == 'high_co2':
                metrics['co2'] = base['co2']+1800*min(1.0, drift*2)
            elif args.scenario == 'offline_drift':
                metrics['temperature'] = base['temperature']+4*drift
            metrics['co2'] = round(metrics['co2']+random.uniform(-15, 15), 1)
            metrics['temperature'] = round(metrics['temperature']+random.uniform(-.2, .2), 2)
            metrics['humidity'] = round(metrics['humidity']+random.uniform(-.5, .5), 2)
            payload = {'message_id': f'sim-{args.device}-{int(time.time()*1000)}',
                       'captured_at': time.time(), 'metrics': metrics}
            info = client.publish(f'{TOPIC_ROOT}/{org}/{args.device}/telemetry',
                                  json.dumps(payload, ensure_ascii=False), qos=1)
            sent += 1
            if info.rc != 0:
                print('发布返回码异常', info.rc)
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        client.publish(f'{TOPIC_ROOT}/{org}/{args.device}/status', json.dumps({'online': True, 'closing': True}), qos=1)
        client.disconnect()
        client.loop_stop()
        print(f'模拟终端已断开；共上报 {sent} 条')

if __name__ == '__main__':
    main()
