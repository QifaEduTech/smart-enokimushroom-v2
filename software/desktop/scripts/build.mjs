import {mkdirSync} from 'node:fs'
import {fileURLToPath} from 'node:url'
import {spawnSync} from 'node:child_process'
const temporary=fileURLToPath(new URL('../../runtime/cache/desktop-build/',import.meta.url))
mkdirSync(temporary,{recursive:true})
const result=spawnSync(process.execPath,[fileURLToPath(new URL('../node_modules/vite/bin/vite.js',import.meta.url)),'build'],{
  cwd:fileURLToPath(new URL('../',import.meta.url)),stdio:'inherit',
  env:{...process.env,TEMP:temporary,TMP:temporary,TMPDIR:temporary},
})
if(result.error)console.error(result.error.message)
process.exit(result.status??1)
