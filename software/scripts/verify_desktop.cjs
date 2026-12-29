// Run with a locally available Playwright package through NODE_PATH.
// Uses a dedicated test batch and archives it after checking the UI.
const { chromium } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const root = path.resolve(__dirname, '..');
const output = path.join(root, 'docs/generated');
const login = Object.fromEntries(fs.readFileSync(path.join(root, 'runtime/login.local.txt'), 'utf8').split(/\r?\n/).filter(s=>s.includes(': ')).map(s=>{const i=s.indexOf(': ');return [s.slice(0,i),s.slice(i+2)]}));
const results = [], errors = [];let createdCode=null,completed=false;
(async()=>{
  const browser = await chromium.launch({headless:true, executablePath:process.env.DESKTOP_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
  const page = await browser.newPage({viewport:{width:1440,height:1050}});
  page.on('pageerror',e=>errors.push(e.message));
  const check=(name)=>results.push({name,passed:true});
  const go=async(name)=>{await page.getByRole('menuitem',{name,exact:true}).click();await page.locator('.breadcrumb').filter({hasText:name}).waitFor();await page.waitForFunction(()=>!document.querySelector('.el-loading-mask'),null,{timeout:30000})};
  const save=async()=>{await page.getByRole('dialog').getByRole('button',{name:'保存',exact:true}).click();await page.getByRole('dialog').waitFor({state:'hidden',timeout:30000})};
  try {
    await page.goto('http://127.0.0.1:8088/');
    await page.getByRole('textbox',{name:'账号',exact:true}).fill(login.Username);
    await page.getByRole('textbox',{name:'密码',exact:true}).fill('invalid-test-password');
    await page.getByRole('button',{name:'登录',exact:true}).click();
    await page.getByText('账号或密码错误',{exact:true}).waitFor();check('错误密码展示服务端原因');
    await page.screenshot({path:path.join(output,'desktop-login.png')});
    await page.getByRole('textbox',{name:'密码',exact:true}).fill(login.Password);
    await page.getByRole('button',{name:'登录',exact:true}).click();
    await page.locator('.breadcrumb').filter({hasText:'种植总览'}).waitFor();
    await page.waitForFunction(()=>!document.querySelector('.el-loading-mask'),null,{timeout:30000});check('真实账号登录与根入口跳转');
    await page.screenshot({path:path.join(output,'desktop-overview.png'),fullPage:true});
    for(const name of ['菌房与批次','环境监测','告警与控制','视觉检测','生长记录','知识助手','报告与档案','系统配置']){await go(name);check(`页面：${name}`)}
    await go('知识助手');await page.getByRole('textbox',{name:'知识问题'}).fill('CO₂超限后系统如何处理？');await page.getByRole('button',{name:'检索并回答',exact:true}).click();await page.locator('.answer').waitFor({timeout:60000});check('真实知识检索与答案展示');
    await go('环境监测');assert.equal(await page.locator('.trend-chart').count(),4);check('四项近期曲线');
    await page.screenshot({path:path.join(output,'desktop-monitor.png'),fullPage:true});
    await go('菌房与批次');await page.getByRole('button',{name:'新建批次',exact:true}).click();
    const dialog=page.getByRole('dialog');const code=`DESKTOP-QA-${Date.now()}`;createdCode=code;
    await dialog.getByLabel('批次编号',{exact:true}).fill(code);
    await dialog.getByLabel('批次名称',{exact:true}).fill('桌面改版验证批次');
    await dialog.getByLabel('菌房名称',{exact:true}).fill('软件验收菌房');
    await save();check('创建专用测试批次');
    await go('告警与控制');await page.getByRole('button',{name:'切换模式',exact:true}).click();await page.getByRole('dialog').locator('.el-select').click();await page.getByRole('option',{name:'手动',exact:true}).click();await save();check('切换手动模式');
    await page.locator('.control-summary').getByText(/采样有效/).waitFor();await page.getByRole('button',{name:'手动控制',exact:true}).click();await save();await page.getByText('人工操作：admin',{exact:true}).first().waitFor();check('手动指令下发与记录');
    await go('生长记录');await page.getByRole('button',{name:'新增记录',exact:true}).click();
    await page.getByRole('dialog').getByLabel('观察记录',{exact:true}).fill('桌面界面验证记录，非真实种植数据');
    await save();await page.getByText('桌面界面验证记录，非真实种植数据',{exact:true}).first().waitFor();check('保存并回查生长记录');
    await go('报告与档案');await page.getByRole('button',{name:'生成报告',exact:true}).click();
    await page.getByRole('button',{name:'查看',exact:true}).first().waitFor();
    await page.getByRole('button',{name:'查看',exact:true}).first().click();await page.getByText('样本数',{exact:true}).waitFor();
    await page.locator('.el-drawer__close-btn').click();check('生成报告与结构化详情');
    const downloadPromise=page.waitForEvent('download');await page.getByRole('button',{name:'CSV',exact:true}).first().click();const download=await downloadPromise;assert.match(download.suggestedFilename(),/\.csv$/);check('鉴权CSV导出');
    await go('菌房与批次');await page.getByRole('textbox',{name:'搜索已加载记录'}).fill(code);
    await page.getByRole('button',{name:'归档',exact:true}).click();await page.getByRole('button',{name:'确定',exact:true}).click();
    await page.getByRole('button',{name:'归档',exact:true}).waitFor();await page.waitForFunction(()=>[...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='归档'&&b.disabled));check('测试批次归档与控制暂停');
    await page.reload();await page.locator('.breadcrumb').filter({hasText:'菌房与批次'}).waitFor();check('刷新保留登录与导航');
    await page.setViewportSize({width:1024,height:768});await go('系统配置');assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));check('1024宽度无页面横向溢出');
    await page.getByRole('button',{name:'退出登录',exact:true}).click();await page.getByRole('heading',{name:'登录工作台',exact:true}).waitFor();check('退出清除登录页面状态');
    assert.deepEqual(errors,[]);check('无页面运行异常');completed=true;
  } finally {
    if(createdCode){
      const response=await page.request.post('http://127.0.0.1:8088/api/auth/login',{data:{username:login.Username,password:login.Password}});
      if(response.ok()){
        const auth=await response.json(),headers={Authorization:`Bearer ${auth.token}`};
        const list=await (await page.request.get('http://127.0.0.1:8088/api/batches',{headers})).json();
        const batch=list.find(b=>b.code===createdCode);
        if(batch&&!batch.archived)await page.request.patch(`http://127.0.0.1:8088/api/batches/${batch.id}`,{headers,data:{archived:true}});
      }
    }
    fs.writeFileSync(path.join(output,'desktop-browser-verification.json'),JSON.stringify({date:new Date().toISOString(),completed,results,errors},null,2));
    await browser.close();
  }
  console.log(JSON.stringify({passed:results.length,errors}));
})().catch(e=>{console.error(e);process.exitCode=1});
