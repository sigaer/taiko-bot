// Loaded before Nitro in the private runtime. Never record paths, DSNs or input data.
import fs from 'node:fs';
import net from 'node:net';
import {syncBuiltinESMExports} from 'node:module';
if(process.env.TAIKO_DA2_INTERNAL_RUN!==process.env.TAIKO_DA2_RUN_ID||!process.env.TAIKO_DA2_RUN_ID||process.env.NITRO_HOST!=='127.0.0.1') throw Error('scope');
const deny=(type)=>{fs.appendFileSync('/tmp/da2-legacy',type+' ');throw Error('Legacy access denied')};
for(const api of [fs,fs.promises]){
 for(const name of ['open','openSync','readFile','readFileSync','writeFile','writeFileSync','createReadStream','createWriteStream']){
  const original=api[name];
  if(!original)continue;
  api[name]=function(path,...args){
    const filename=String(path);
    if(filename.includes('/home/sigaer/')||/\.(sqlite3?|db)(-wal|-shm)?$/i.test(filename)
      || /(^|\/)(userdata|songs|storage|\.data|data)\/.*\.jsonl?$|(^|\/)config\.json$/i.test(filename))deny('legacy-file');
    return original.call(this,path,...args);
  }
 }
}
const connect=net.Socket.prototype.connect;
net.Socket.prototype.connect=function(...args){
 const target=Array.isArray(args[0])?args[0][0]:args[0];
 if([3306,33060].includes(Number(target?.port??target))||String(target?.path??target).includes('mysql.sock'))deny('mysql');
 return connect.apply(this,args);
};
syncBuiltinESMExports();
