import { defineConfig } from 'vite'
import uni from '@dcloudio/vite-plugin-uni'
export default defineConfig({plugins:[uni()],server:{host:'127.0.0.1',port:5178,strictPort:true,proxy:{'/api':{target:process.env.ENOKI_API_URL||'http://127.0.0.1:8088',changeOrigin:true}}}})
