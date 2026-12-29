"""Shared report bytes used by download and report attestation."""
import csv
import io

from jinja2 import Environment, select_autoescape

_TEMPLATE = Environment(autoescape=select_autoescape(default=True)).from_string('''<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><title>批次报告</title>
<style>body{font:16px sans-serif;max-width:900px;margin:48px auto}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ddd;padding:12px}</style>
<h1>菇智未来 · 批次事实报告</h1><p>{{code}} / {{data.date}} / {{data.period}}</p>
<p>数据来源：{{data.sources|join(", ")}}</p>
<table><tr><th>指标</th><th>最小</th><th>最大</th><th>平均</th><th>有效样本</th></tr>
{% for k,v in statistics %}<tr><td>{{k}}</td><td>{{v.min}}</td><td>{{v.max}}</td><td>{{v.avg}}</td><td>{{v.count}}</td></tr>{% endfor %}</table>
<p>{{data.note}}</p><p>记录数量：{{counts}}</p><p>报告 ID：{{data.id}}</p>
{% if commands %}<h2>控制与执行回执</h2><ul>{% for command in commands %}<li>记录 #{{command.id}} · {{command.command_id}} · {{command.device}} · {{command.status}}</li>{% endfor %}</ul>{% endif %}
</html>''')


def render_report(code, data, format):
    statistics = sorted(data['statistics'].items())
    if format == 'csv':
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['batch', 'date', 'metric', 'min', 'max', 'avg', 'count'])
        # Preserve the earlier CSV column contract for existing clients.
        for name, values in data['statistics'].items():
            writer.writerow([code, data['date'], name, *[values[key] for key in ('min', 'max', 'avg', 'count')]])
        return output.getvalue().encode('utf-8-sig')
    counts = ', '.join(f'{key}: {value}' for key, value in sorted(data['counts'].items()))
    return _TEMPLATE.render(code=code, data=data, statistics=statistics, counts=counts,
                            commands=data.get('commands', [])).encode('utf-8')
