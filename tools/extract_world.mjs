// Read-only factual export from the installed client. libwz is MIT licensed;
// supply its installed module with --module. No game images or audio are exported.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {pathToFileURL} from 'node:url';

const args=Object.fromEntries(Array.from({length:(process.argv.length-2)/2},(_,i)=>[process.argv[2+i*2],process.argv[3+i*2]]));
for(const key of ['--module','--data','--output'])if(!args[key])throw Error('Required: --module --data --output');
const {init,WzFile,MapleVersion,PropertyType:T}=await import(pathToFileURL(path.resolve(args['--module'])));
await init({forceWasm:true});
const catalog={schema:2,maps:{},items:{}};
function tree(p){
 if(!p)return null;
 switch(p.getPropertyType()){
 case T.SHORT:return p.getShort();case T.INT:return p.getInt();case T.LONG:return Number(p.getLong());
 case T.FLOAT:return p.getFloat();case T.DOUBLE:return p.getDouble();case T.STRING:return p.getString();
 case T.SUB:return Object.fromEntries(p.wzProperties().map(q=>[q.getName(),tree(q)]));
 default:return null;
 }
}
function floors(node,keys=[]){if(!node||typeof node!=='object')return [];if(['x1','y1','x2','y2'].every(k=>k in node))return [{...node,id:keys.at(-1),layer:keys[0],group:keys[1]}];return Object.entries(node).flatMap(([key,value])=>floors(value,[...keys,key]));}
const relative='Map/Map/Map0/Map0_000.wz';
const source=path.join(args['--data'],relative);
const file=new WzFile(source,779,MapleVersion.BMS);
if(file.parseWzFile()!==1)throw Error('Unsupported game data format');
let count=0,spawns=0;const currentMaps=new Set();
for(const image of file.getWzDirectory().wzImages()){
 image.parseImage();const id=String(Number(image.getName().replace('.img','')));
 currentMaps.add(id);const record=catalog.maps[id] ||= {id:Number(id),name:'Unknown map '+id,name_status:'unverified_name'};
 const life=tree(image.getFromPath('life'))||{};
 record.spawns=Object.values(life).filter(s=>s&&['m','n'].includes(s.type)).map(s=>({kind:s.type==='m'?'monster':'npc',id:Number(s.id),x:s.x,y:s.cy??s.y,fh:s.fh,rx0:s.rx0,rx1:s.rx1,mobTime:s.mobTime??0,hidden:!!s.hide}));
 record.floors=floors(tree(image.getFromPath('foothold'))).map(f=>Object.fromEntries(Object.entries(f).filter(([k])=>['id','layer','group','x1','y1','x2','y2','prev','next'].includes(k))));
 record.ropes=Object.values(tree(image.getFromPath('ladderRope'))||{});
 record.portals=Object.values(tree(image.getFromPath('portal'))||{});
 record.bounds=Object.fromEntries(Object.entries(tree(image.getFromPath('info'))||{}).filter(([k])=>k.startsWith('VR')));
 spawns+=record.spawns.length;count++;
}
catalog.maps=Object.fromEntries(Object.entries(catalog.maps).filter(([id])=>currentMaps.has(id)));
catalog.provenance='Installed Classic World data, read-only export; static facts do not establish tested transit';
catalog.sources=[{relative,sha256:crypto.createHash('sha256').update(fs.readFileSync(source)).digest('hex'),version:779}];
function readFile(relative,visit){
 const filename=path.join(args['--data'],relative);const wz=new WzFile(filename,779,MapleVersion.BMS);
 if(wz.parseWzFile()!==1)throw Error('Unsupported data file '+relative);
 for(const image of wz.getWzDirectory().wzImages()){image.parseImage();visit(image);}
 catalog.sources.push({relative,sha256:crypto.createHash('sha256').update(fs.readFileSync(filename)).digest('hex'),version:779});
}
readFile('Item/Consume/Consume_000.wz',image=>{
 for(const item of image.wzProperties()){
  const id=String(Number(item.getName()));const known=(catalog.items[id] ||= {name:'Unknown item '+id,name_status:'unverified_name'});
  const data=tree(item);const spec=data?.spec||{};
  for(const key of ['hp','mp','hpR','mpR'])if(typeof spec[key]==='number')known[key]=spec[key];
 }
});
catalog.skills={};
readFile('Skill/_Canvas/_Canvas_000.wz',image=>{
 const list=image.getFromPath('skill');if(!list)return;
 for(const skill of list.wzProperties()){
  const data=tree(skill);
  catalog.skills[String(Number(skill.getName()))]=Object.fromEntries(Object.entries(data||{}).filter(([k])=>['req','level','common','maxLevel','masterLevel','invisible'].includes(k)));
 }
});
catalog.npcs={};
readFile('String/String_000.wz',image=>{
 const category=image.getName().replace('.img','');
 function walk(node){
  const children=node.wzProperties?.()||[];
  const data=tree(node);
  const id=String(Number(node.getName()));
  if(/^\d+$/.test(node.getName()) && data && typeof data==='object'){
   if(category==='Map' && typeof data.mapName==='string' && catalog.maps[id]){catalog.maps[id].name=data.mapName;delete catalog.maps[id].name_status;}
   if(category==='Npc' && typeof data.name==='string')catalog.npcs[id]={name:data.name};
   if(category==='Skill' && typeof data.name==='string')(catalog.skills[id] ||= {}).name=data.name;
   if(['Cash','Consume','Eqp','Etc','Ins','Pet'].includes(category) && typeof data.name==='string'){const item=(catalog.items[id] ||= {});item.name=data.name;delete item.name_status;}
  }
  for(const child of children)if(child.getPropertyType()===T.SUB)walk(child);
 }
 for(const property of image.wzProperties())if(property.getPropertyType()===T.SUB)walk(property);
});
for(const kind of ['maps','items','skills','npcs'])for(const [id,record] of Object.entries(catalog[kind])){
 if(typeof record.name==='string' && /[\uD800-\uDFFF]/u.test(record.name)){
  record.name='Unknown '+kind.slice(0,-1)+' '+id;record.name_status='unsupported_encoding';
 }
}
fs.writeFileSync(args['--output'],JSON.stringify(catalog));
console.log(JSON.stringify({maps:count,spawns,bytes:fs.statSync(args['--output']).size}));
