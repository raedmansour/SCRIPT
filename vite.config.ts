import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const environment=(globalThis as {process?:{env:Record<string,string|undefined>}}).process?.env;
const proxy={'/api/v1':{target:environment?.SCRIPT_BACKEND_URL||'http://127.0.0.1:8765',changeOrigin:false}};
const deny=['.env','.env.*','*.{crt,pem,key}','**/.git/**','**/.script-data/**',
  '**/*.sqlite3*','**/credentials.json','**/*.srt','**/*.SRT','**/.venv/**','**/.codex/**'];
export default defineConfig({
  plugins:[react()],
  server:{
    host:'127.0.0.1',port:5151,strictPort:true,open:false,proxy,
    fs:{strict:true,deny},
    watch:{ignored:['**/.venv/**','**/.script-data/**']}
  },
  preview:{host:'127.0.0.1',port:5151,strictPort:true,proxy},
  base:'./'
});
