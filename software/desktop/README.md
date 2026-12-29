# 电脑管理端

Vue 3 + Element Plus + ECharts，复用现有Python `/api`。不另建数据库，不使用模拟数字代替真实返回。

## 开发与构建

在desktop目录运行：

```cmd
npm ci --cache .npm-cache
npm test
npm run build
```

日常开发可运行`npm run dev`，访问`http://127.0.0.1:5179/desktop/`；Vite将/api代理到8088。生产产物为desktop/dist，项目的`scripts\setup.cmd`会安装锁定依赖并构建电脑端及手机端。构建后首次挂载需重启Python应用。

构建脚本将临时文件放在项目runtime/cache/desktop-build。当前Windows/Node环境下esbuild大文件转换会出现临时文件删除被拒绝，故生产JS使用Terser压缩、target为esnext，面向现代Chrome/Edge浏览器；ECharts只注册折线、坐标轴和提示框，未引入无关图表类型。

生产入口`http://localhost:8088/`跳转`/desktop/`，页面导航使用hash，刷新不依赖服务端SPA通配路由。旧NiceGUI在`/legacy/`保留，uni-app在`/mobile/`保留。未构建desktop/dist时后端回退原NiceGUI根入口。

## 页面范围

登录、批次、四项近期环境曲线、告警与控制、视觉与模型/实验、生长观察、知识文档与引用问答、报告档案及配置。仅管理员展示模型登记/配置等入口，真实授权仍由API判断。

当前历史接口仅返回批次近期记录，页面搜索只搜索已加载数据；未实现服务端组织/设备/日期筛选和四类统计，不冒充参数交付完成。详见docs/generated/2026-11-20-parameter-audit.md。

会话存于当前标签页sessionStorage；退出清除令牌与页面数据，401清除当前会话；后端仍按既有登录会话有效期处理。切换页面/批次取消旧读取并清空上下文，避免迟到响应覆盖新批次。图片通过鉴权请求转临时对象URL，不把令牌放URL。
