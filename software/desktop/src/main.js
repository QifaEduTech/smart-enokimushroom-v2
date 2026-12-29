import {createApp} from 'vue'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
import App from './App.vue'
import PublicProductTrace from './components/PublicProductTrace.vue'
import PublicReportProof from './components/PublicReportProof.vue'
import './style.css'
const txId=new URLSearchParams(location.search).get('proof')
const traceCode=new URLSearchParams(location.search).get('trace')
let application
if(traceCode!==null)application=createApp(PublicProductTrace,{initialCode:traceCode})
else if(txId!==null)application=createApp(PublicReportProof,{txId})
else application=createApp(App)
application.use(ElementPlus,{locale:zhCn}).mount('#app')
