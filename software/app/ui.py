import asyncio
import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo
import httpx
from nicegui import app,ui
from .config import settings

def configure_ui(prefix=''):

    @ui.page(prefix+'/')
    def login_page():
        ui.colors(primary='#12634b',secondary='#9bc857',accent='#b98b43',positive='#217756')
        ui.add_head_html('<meta name="description" content="菇智未来 · Python竞赛工作台">')
        ui.add_css('body{background:#f4f6f2;font-family:Inter,"Microsoft YaHei",sans-serif}.q-card{border-radius:18px}')
        with ui.column().classes('w-full min-h-screen items-center justify-center'):
            with ui.card().classes('w-full max-w-md p-10 gap-5'):
                ui.label('菇智未来').classes('text-3xl font-bold text-green-900')
                ui.label('智慧种植 · 竞赛工作台').classes('text-lg text-gray-600')
                ui.label('批次、识别、决策与记录，在同一条流程中完成。').classes('text-gray-500')
                username=ui.input('账号',value='admin').classes('w-full')
                password=ui.input('密码',password=True,password_toggle_button=True).classes('w-full')
                async def sign_in():
                    try:
                        async with httpx.AsyncClient() as client:
                            r=await client.post(f'http://127.0.0.1:{settings()["web_port"]}/api/auth/login',json={'username':username.value,'password':password.value})
                        r.raise_for_status();app.storage.user['token']=r.json()['token'];app.storage.user['username']=username.value
                        ui.navigate.to(prefix+'/desk')
                    except Exception:ui.notify('账号或密码错误，或服务暂不可用',type='negative')
                ui.button('进入工作台',on_click=sign_in).classes('w-full')
                password.on('keydown.enter',sign_in)
                ui.label('首次登录信息见项目 runtime/login.local.txt').classes('text-xs text-gray-400')

    @ui.page(prefix+'/desk')
    async def desktop():
        ui.colors(primary='#12634b',secondary='#9bc857',accent='#b98b43',positive='#217756')
        token=app.storage.user.get('token')
        if not token:
            ui.navigate.to(prefix+'/');return
        ui.add_css('body{background:#f3f5f1;font-family:"Microsoft YaHei",sans-serif}.q-card{border-radius:14px;box-shadow:0 2px 12px #123b2710}.nicegui-content{padding:24px}.q-table__title{font-size:16px}')
        async def api(method,path,**kw):
            async with httpx.AsyncClient(timeout=120) as client:
                r=await client.request(method,f'http://127.0.0.1:{settings()["web_port"]}/api'+path,headers={'Authorization':f'Bearer {token}'},**kw)
            if r.status_code==401:ui.navigate.to(prefix+'/');raise RuntimeError('登录过期')
            if r.status_code>=400:
                try:reason=r.json().get('detail',r.text)
                except Exception:reason=r.text
                ui.notify(str(reason)[:500],type='negative');raise RuntimeError(str(reason))
            return r.json() if 'application/json' in r.headers.get('content-type','') else r

        try:batch_list=await api('GET','/batches')
        except Exception:return
        state={'batch':batch_list[0]['id'] if batch_list else None,'page':'总览'}
        live={}
        with ui.header().classes('items-center justify-between px-6 bg-green-900'):
            with ui.row().classes('items-center gap-4'):
                ui.label('菇智未来').classes('text-xl font-bold')
                ui.label('AI 智慧种植工作台').classes('text-sm opacity-80')
            with ui.row().classes('items-center'):
                ui.label(app.storage.user.get('username','')).classes('text-sm')
                def logout():app.storage.user.clear();ui.navigate.to(prefix+'/')
                ui.button('退出',on_click=logout).props('flat color=white')
        with ui.left_drawer(value=True).classes('bg-white p-4').props('width=210 bordered'):
            ui.label('项目工作区').classes('text-xs text-gray-400 uppercase mb-3')
            for label,icon in [('总览','dashboard'),('菌房与批次','grass'),('监测与控制','tune'),('视觉与模型','center_focus_strong'),('生长记录','timeline'),('知识助手','menu_book'),('报告与档案','description'),('系统配置','settings')]:
                async def change_page(page=label):state['page']=page;await render()
                ui.button(label,icon=icon,on_click=change_page).props('flat align=left').classes('w-full py-2')
            ui.separator().classes('my-4')
            ui.label('硬件接口已预留\n模拟来源始终单独标识').classes('text-xs text-gray-500')
        with ui.row().classes('w-full items-center justify-between mb-3'):
            batch_select=ui.select({b['id']:f'{b["code"]} · {b["name"]}' for b in batch_list},value=state['batch'],label='当前种植批次').classes('w-96')
            async def select_batch(e):state['batch']=e.value;await render()
            batch_select.on_value_change(select_batch)
            ui.button('刷新当前页面',icon='refresh',on_click=lambda:render()).props('outline')
        content=ui.column().classes('w-full gap-5')

        def display_rows(rows):
            converted=[]
            for row in rows:
                output={}
                for key,value in row.items():
                    if isinstance(value,(dict,list)):value=json.dumps(value,ensure_ascii=False)
                    elif isinstance(value,bool):value='是' if value else '否'
                    elif key=='at' and isinstance(value,(int,float)):value=datetime.fromtimestamp(value,ZoneInfo('Asia/Shanghai')).strftime('%m-%d %H:%M:%S')
                    output[key]=value
                converted.append(output)
            return converted

        def table(rows,columns,title=None):
            return ui.table(columns=[{'name':key,'label':label,'field':key,'align':'left','sortable':True} for key,label in columns],rows=display_rows(rows),row_key='id',pagination=8,title=title).classes('w-full')

        async def action(method,path,body=None):
            try:
                result=await api(method,path,**({'json':body} if body is not None else {}));ui.notify('已保存',type='positive');await render();return result
            except RuntimeError:return None

        async def render():
            live.clear()
            content.clear()
            with content:
                ui.label(state['page']).classes('text-2xl font-bold text-green-950')
                bid=state['batch']
                info=await api('GET',f'/batches/{bid}/overview') if bid else None
                if info:
                    ui.label(f'{info["batch"]["room"]} / {info["batch"]["stage"]} · 来源 {info["batch"]["source"]} · {info["batch"]["mode"]}').classes('text-gray-500')
                if state['page']=='总览':
                    health=await api('GET','/health')
                    with ui.row().classes('w-full gap-4'):
                        for key,label,unit in [('temperature','温度','℃'),('humidity','湿度','%'),('co2','CO₂','ppm'),('lux','光照','Lux')]:
                            val=(info or {}).get('latest') or {}
                            with ui.card().classes('flex-1 min-w-40 p-6'):
                                ui.label(label).classes('text-gray-500')
                                fresh=val.get('quality')=='VALID' and 0<=time.time()-val.get('at',0)<=20
                                reading=ui.label(f'{val.get(key) if fresh else "—"} {unit}').classes('text-3xl font-bold')
                                quality=ui.label(f'{val.get("source","暂无采样")} / {val.get("quality","未就绪") if fresh else "暂无新鲜有效采样"}').classes('text-xs')
                                live[key]=(reading,quality,unit)
                    with ui.card().classes('w-full p-5'):
                        ui.label('系统就绪状态').classes('font-bold')
                        ui.label(f'MySQL：{health["database"]}　YOLO：{"已通过加载验证" if health["model_ready"] else "未配置模型"}　硬件：接口预留')
                        embed=health.get('embedding',{})
                        ui.label(f'知识向量模型：{embed.get("model","未配置")} · {embed.get("reason","")}').classes('text-sm')
                        ui.label('模型缺失时不产生检测框；未连接设备时不产生真实控制回执。').classes('text-gray-500')
                    if info:live['alarms']=table(info['alarms'],[('id','编号'),('type','异常'),('status','状态'),('reason','依据')],'当前批次告警')
                elif state['page']=='菌房与批次':
                    table(await api('GET','/batches'),[('id','编号'),('code','批次'),('name','名称'),('room','菌房'),('source','来源'),('stage','阶段')])
                    with ui.card().classes('w-full p-5'):
                        ui.label('新建种植批次').classes('font-bold')
                        with ui.row().classes('w-full'):
                            code=ui.input('批次编号',value='ENOKI-DEMO-001');name=ui.input('批次名称',value='一号金针菇演示批次');room=ui.input('菌房',value='一号菌房')
                            source=ui.select({'simulated':'模拟终端','replay':'历史回放','device':'真实设备接口'},value='simulated',label='数据来源')
                        async def create():
                            try:
                                b=await api('POST','/batches',json={'code':code.value,'name':name.value,'room':room.value,'source':source.value});ui.navigate.to(prefix+'/desk')
                            except RuntimeError:pass
                        ui.button('创建批次',on_click=create)
                    if bid:
                        with ui.card().classes('w-full p-5'):
                            stage=ui.select(['培育期','催蕾期','生长期','采收期'],value=info['batch']['stage'],label='生长阶段')
                            ui.button('记录阶段变更',on_click=lambda:action('PATCH',f'/batches/{bid}',{'stage':stage.value}))
                            ui.button('归档批次',on_click=lambda:action('PATCH',f'/batches/{bid}',{'archived':True})).props('outline')
                elif state['page']=='监测与控制' and bid:
                    with ui.card().classes('w-full p-5'):
                        with ui.row().classes('items-center'):
                            scenario=ui.select({'NORMAL':'正常','LOW_HUMIDITY':'湿度偏低','HIGH_CO2':'CO₂偏高','HIGH_TEMP':'高温','OFFLINE':'设备失联','COMMAND_TIMEOUT':'指令超时','RECOVERY':'故障恢复'},value=info['batch']['scenario'],label='模拟场景').classes('w-56')
                            ui.button('切换场景',on_click=lambda:action('PATCH',f'/batches/{bid}',{'scenario':scenario.value}))
                            mode=ui.select({'AUTO':'自动','MANUAL':'手动','PAUSED':'暂停'},value=info['batch']['mode'],label='控制模式').classes('w-40')
                            ui.button('应用模式',on_click=lambda:action('PATCH',f'/batches/{bid}',{'mode':mode.value}))
                        with ui.row().classes('items-center'):
                            device=ui.select({'fan':'风机','humidifier':'加湿器','light':'补光','cooler':'制冷接口'},value='fan',label='设备')
                            value=ui.number('目标值 %',value=70,min=0,max=100,precision=0)
                            ui.button('发送手动指令',on_click=lambda:action('POST',f'/batches/{bid}/commands',{'device':device.value,'value':int(value.value)}))
                        ui.label('需手动模式且采样新鲜有效；软件模拟不等于真实设备效果。').classes('text-xs text-gray-500')
                    telemetry=await api('GET',f'/batches/{bid}/telemetry?limit=100')
                    if telemetry:
                        ui.echart({'tooltip':{'trigger':'axis'},'legend':{'data':['湿度','温度']},'xAxis':{'type':'category','data':[datetime.fromtimestamp(t['at']).strftime('%H:%M:%S') for t in telemetry]},'yAxis':{'type':'value'},'series':[{'name':label,'type':'line','data':[t.get(key) for t in telemetry],'connectNulls':False} for key,label in [('humidity','湿度'),('temperature','温度')]]}).classes('w-full h-64')
                    with ui.expansion('阶段配方与规则版本',icon='tune').classes('w-full bg-white rounded-xl p-3'):
                        fields={}
                        labels={'temperature_max':'温度上限','humidity_min':'湿度下限','humidity_recover':'湿度恢复值','co2_max':'CO₂上限','co2_recover':'CO₂恢复值','hold_seconds':'持续秒数','cooldown_seconds':'冷却秒数'}
                        with ui.row():
                            for key,label in labels.items():fields[key]=ui.number(label,value=info['recipe'][key])
                        note=ui.input('配方依据',value=info['recipe']['note']).classes('w-full')
                        async def recipe_save():
                            payload={k:(int(w.value) if k.endswith('seconds') else w.value) for k,w in fields.items()};payload['note']=note.value
                            await action('POST',f'/batches/{bid}/recipe',payload)
                        ui.label(f'当前版本 v{info["recipe"]["version"]}');ui.button('保存新配方版本',on_click=recipe_save)
                    live['commands']=table(info['commands'],[('id','指令'),('device','设备'),('value','目标值'),('status','回执状态'),('reason','决策依据')],'控制记录')
                    live['alarms']=table(info['alarms'],[('id','编号'),('type','类型'),('status','状态'),('reason','依据')],'告警处理')
                    with ui.row().classes('w-full items-center'):
                        alarm_id=ui.number('告警编号',precision=0);review_action=ui.select({'ack':'确认','resolve':'处置完成','close':'关闭','false_positive':'标记误报'},value='ack',label='动作');review_note=ui.input('处理记录').classes('flex-1')
                        risk=ui.select({'PENDING':'待评估','LOW':'低风险','MEDIUM':'中风险','HIGH':'高风险'},value='PENDING',label='视觉复核风险')
                        ui.button('记录处置',on_click=lambda:action('POST',f'/alarms/{int(alarm_id.value or 0)}/review',{'action':review_action.value,'note':review_note.value or '','risk_level':risk.value}))
                    ui.label('视觉风险由人工依据记录，不由模型置信度自动换算。').classes('text-xs text-gray-500')
                    async def replay_upload(e):
                        try:await api('POST',f'/batches/{bid}/replay',files={'file':(e.file.name,await e.file.read())});ui.notify('回放导入完成');await render()
                        except RuntimeError:pass
                    with ui.expansion('CSV 回放导入').classes('w-full'):
                        ui.label('回放批次使用；列：captured_at,temperature,humidity,co2,lux');ui.upload(on_upload=replay_upload,label='上传CSV',auto_upload=True,max_file_size=2*1024*1024)
                elif state['page']=='视觉与模型':
                    models=await api('GET','/models')
                    ui.label('真实模型推理' if models['model_ready'] else '模型未就绪：请放入权重、登记类别并激活。当前不训练数据集。').classes('text-lg')
                    if bid:
                        async def upload_image(e):
                            try:
                                result=await api('POST',f'/batches/{bid}/vision',files={'file':(e.file.name,await e.file.read())});ui.notify(f'检测完成，记录{result["id"]}');await render()
                            except RuntimeError:pass
                        async def upload_video(e):
                            try:
                                result=await api('POST',f'/batches/{bid}/video',files={'file':(e.file.name,await e.file.read())});ui.notify(f'视频任务{result["id"]}已提交');await render()
                            except RuntimeError:pass
                        with ui.row().classes('w-full'):
                            ui.upload(label='上传图片识别',on_upload=upload_image,auto_upload=True,max_file_size=10*1024*1024).classes('flex-1')
                            ui.upload(label='视频抽帧任务',on_upload=upload_video,auto_upload=True,max_file_size=100*1024*1024).classes('flex-1')
                        results=await api('GET',f'/batches/{bid}/inferences');table(results,[('id','检测记录'),('model_version','模型版本'),('status','状态'),('elapsed_ms','耗时ms'),('review_status','复核')])
                        if results:
                            ids={r['id']:f'检测 {r["id"]}' for r in results};select=ui.select(ids,value=results[0]['id'],label='图像回查')
                            picture=ui.column().classes('w-full')
                            async def show_image():
                                r=await api('GET',f'/inferences/{select.value}/image?annotated=true')
                                import base64
                                picture.clear()
                                with picture:ui.image('data:image/png;base64,'+base64.b64encode(r.content).decode()).classes('max-w-3xl')
                            ui.button('显示检测图',on_click=show_image)
                    with ui.expansion('模型登记与版本切换').classes('w-full bg-white rounded-xl p-4'):
                        table(models['items'],[('id','编号'),('name','名称'),('version','版本'),('active','启用'),('license','许可')])
                        manifest=ui.textarea('模型登记JSON',value=json.dumps({'name':'金针菇检测','version':'v1','path':'models/best.pt','classes':['请填写真实类别'],'conf_threshold':0.25,'iou_threshold':0.45,'license':'请核验权重许可','metrics':{}},ensure_ascii=False,indent=2)).classes('w-full')
                        async def register():
                            try:await action('POST','/models',json.loads(manifest.value))
                            except ValueError:ui.notify('JSON格式错误',type='negative')
                        ui.button('登记模型',on_click=register)
                        model_id=ui.number('激活模型编号',precision=0);ui.button('激活 / 回滚到此版本',on_click=lambda:action('POST',f'/models/{int(model_id.value or 0)}/activate'))
                    table(await api('GET','/jobs'),[('id','任务'),('type','类型'),('status','状态'),('frames','已处理帧'),('error','错误')],'任务状态')
                    with ui.expansion('数据集校验与外部评估结果').classes('w-full bg-white p-4'):
                        dataset_path=ui.input('数据集路径（datasets下）',value='datasets/enoki-v1').classes('w-full')
                        classes=ui.input('有序类别，用英文逗号分隔').classes('w-full')
                        validation=ui.column().classes('w-full')
                        async def check_dataset():
                            try:
                                result=await api('POST','/datasets/validate',json={'path':dataset_path.value,'classes':[x.strip() for x in classes.value.split(',') if x.strip()]})
                                validation.clear()
                                with validation:ui.json_editor({'content':{'json':result}}).props('read-only').classes('w-full')
                            except RuntimeError:pass
                        ui.button('检查标签与跨分区重复',on_click=check_dataset)
                        experiment=ui.textarea('导入外部评估JSON',value=json.dumps({'name':'请填写真实实验名称','dataset_version':'','model_version':'','split':'test','metrics':{},'source':'请填写真实评估报告来源'},ensure_ascii=False,indent=2)).classes('w-full')
                        async def import_result():
                            try:await action('POST','/experiments',json.loads(experiment.value))
                            except ValueError:ui.notify('JSON无效',type='negative')
                        ui.button('导入评估摘要（不执行训练）',on_click=import_result)
                        table(await api('GET','/experiments'),[('id','实验'),('name','名称'),('model_version','模型'),('dataset_version','数据'),('metrics','指标'),('source','来源')])
                elif state['page']=='生长记录' and bid:
                    observations=await api('GET',f'/batches/{bid}/growth')
                    ui.label(observations['note']).classes('text-gray-600')
                    if observations['observed_height_change_mm_per_day'] is not None:ui.label(f'已记录高度变化：{observations["observed_height_change_mm_per_day"]} mm/天（人工测量）')
                    table(observations['items'],[('id','记录'),('stage','阶段'),('height_mm','高度mm'),('count','观察数量'),('method','方法'),('note','观察备注')])
                    with ui.card().classes('w-full p-5'):
                        with ui.row():
                            growth_stage=ui.select(['培育期','催蕾期','生长期','采收期'],value=info['batch']['stage'],label='阶段')
                            height=ui.number('实测高度mm（可留空）',min=0,max=1000)
                            amount=ui.number('观察数量（可留空）',min=0,precision=0)
                        method=ui.input('测量方法',value='人工观察').classes('w-full');observation=ui.textarea('观察与处理记录').classes('w-full')
                        async def add_growth():await action('POST',f'/batches/{bid}/growth',{'stage':growth_stage.value,'height_mm':height.value,'count':int(amount.value) if amount.value is not None else None,'method':method.value,'note':observation.value or ''})
                        ui.button('保存生长观察',on_click=add_growth)
                        ui.label('成熟度和采收时间预测需后续数据及模型，本页面不生成假预测。').classes('text-xs text-gray-500')
                elif state['page']=='知识助手':
                    with ui.card().classes('w-full p-5'):
                        source=ui.input('文档来源说明',value='本项目操作规范').classes('w-full')
                        async def doc_upload(e):
                            try:await api('POST','/knowledge/documents',files={'file':(e.file.name,await e.file.read())},data={'source':source.value});ui.notify('已解析，可检索');await render()
                            except RuntimeError:pass
                        ui.upload(label='导入文字PDF / DOCX / Markdown / TXT',on_upload=doc_upload,auto_upload=True,max_file_size=20*1024*1024).classes('w-full')
                        ui.button('构建 / 更新向量索引',on_click=lambda:action('POST','/knowledge/index'))
                        ui.label('本地中文模型准备后可离线向量检索；向量模型不可用时降级关键词证据，模式始终明确标记。').classes('text-gray-500 text-sm')
                    documents=await api('GET','/knowledge/documents');table(documents,[('id','编号'),('name','文档'),('source','来源'),('chunk_count','片段数'),('status','状态')])
                    question=ui.textarea('结合当前批次提问',value='CO₂超限后系统如何处理？').classes('w-full')
                    answer_area=ui.column().classes('w-full')
                    async def ask():
                        try:
                            result=await api('POST','/knowledge/ask',json={'question':question.value,'batch_id':bid});answer_area.clear()
                            with answer_area:
                                ui.badge(result['mode']);ui.markdown(result['answer'])
                                for warning in result['warnings']:ui.label(warning).classes('text-orange-800')
                                for i,c in enumerate(result['citations']):
                                    with ui.expansion(f'[{i+1}] {c["name"]} · 第{c["chunk"]}段').classes('w-full bg-white'):
                                        ui.label(c['text']);ui.label(c['source']).classes('text-xs text-gray-500')
                        except RuntimeError:pass
                    ui.button('检索并回答',icon='search',on_click=ask)
                elif state['page']=='报告与档案' and bid:
                    date=ui.input('起始日期 YYYY-MM-DD',value=datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat())
                    period=ui.select({'day':'日报','week':'七日报告'},value='day',label='周期')
                    async def generate():await action('POST',f'/batches/{bid}/reports?date={date.value}&period={period.value}')
                    ui.button('生成事实报告',on_click=generate)
                    archive=await api('GET',f'/batches/{bid}/archive')
                    table(archive['report'],[('id','报告编号'),('date','日期'),('period','周期'),('sources','来源')])
                    report_id=ui.number('导出报告编号',value=archive['report'][0]['id'] if archive['report'] else None,precision=0)
                    async def export(format):
                        try:r=await api('GET',f'/reports/{int(report_id.value or 0)}/export?format={format}');ui.download.content(r.content,f'report-{int(report_id.value)}.{format}')
                        except RuntimeError:pass
                    with ui.row():
                        ui.button('下载 HTML 报告',on_click=lambda:export('html'));ui.button('下载 CSV',on_click=lambda:export('csv'))
                    analysis_area=ui.column().classes('w-full')
                    async def report_analysis():
                        try:
                            result=await api('POST',f'/reports/{int(report_id.value or 0)}/explain');analysis_area.clear()
                            with analysis_area:
                                ui.badge(result['mode']);ui.markdown(result['answer'])
                                for citation in result['citations']:ui.label(f'{citation["name"]} 第{citation["chunk"]}段：{citation["text"]}')
                        except RuntimeError:pass
                    ui.button('依据知识库解释报告（可选）',on_click=report_analysis)
                    table(archive['event'],[('id','记录'),('at','时间'),('title','事件'),('source','来源'),('detail','详情')],'批次事件档案')
                elif state['page']=='系统配置':
                    h=await api('GET','/health');ui.json_editor({'content':{'json':h}}).props('read-only').classes('w-full')
                    try:cfg=await api('GET','/settings')
                    except RuntimeError:return
                    with ui.card().classes('w-full p-5'):
                        ui.label('模型服务配置（管理员）').classes('font-bold')
                        fields={}
                        for key,label in [('embedding_base_url','Embedding兼容API地址'),('embedding_model','Embedding模型名称'),('llm_base_url','LLM兼容API地址'),('llm_model','LLM模型名称')]:fields[key]=ui.input(label,value=cfg.get(key,'')).classes('w-full')
                        llm_key=ui.input('LLM密钥（留空保留原值）',password=True).classes('w-full');embed_key=ui.input('Embedding密钥（留空保留原值）',password=True).classes('w-full')
                        async def save_config():
                            payload={k:v.value for k,v in fields.items()}
                            if llm_key.value:payload['llm_api_key']=llm_key.value
                            if embed_key.value:payload['embedding_api_key']=embed_key.value
                            await action('PUT','/settings',payload)
                        ui.button('保存配置',on_click=save_config)
                    ui.label('硬件使用 /api/devices/telemetry、/commands、/ack；协议见 docs/hardware-api.md。备份恢复使用项目脚本。').classes('text-gray-600')
                else:ui.label('请先创建并选择种植批次。')
        async def refresh_live():
            bid=state['batch'];page=state['page']
            if not bid or page not in ('总览','监测与控制') or not live:return
            try:
                info=await api('GET',f'/batches/{bid}/overview')
                if bid!=state['batch'] or page!=state['page']:return
                val=info['latest'] or {};fresh=val.get('quality')=='VALID' and 0<=time.time()-val.get('at',0)<=20
                for key in ('temperature','humidity','co2','lux'):
                    if key in live:
                        label,quality,unit=live[key];label.set_text(f'{val.get(key) if fresh else "—"} {unit}')
                        quality.set_text(f'{val.get("source","无采样")} / {val.get("quality") if fresh else "暂无新鲜有效采样"}')
                for key in ('alarms','commands'):
                    if key in live:live[key].rows=display_rows(info[key]);live[key].update()
            except Exception:pass
        ui.timer(5,refresh_live)
        await render()
