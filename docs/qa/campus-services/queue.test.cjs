const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../../../addons/ideastone_campus_services/static/src/queue.js'),'utf8');
const modulePromise=import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);
const identity={db:'qa',uid:7,company:2};
const roster={id:12,label:'Class',version:{sheet:'2026-06-15',lines:[]},rows:[{id:9,name:'Student',status:'present'}]};
const queue={12:roster};

test('queued attendance is isolated by database, user and college',async()=>{
  const {queueKey}=await modulePromise;
  const keys=[identity,{...identity,db:'other'},{...identity,uid:8},{...identity,company:3}].map(queueKey);
  assert.equal(new Set(keys).size,4);
  assert.throws(()=>queueKey({uid:7,company:2}));
});
test('saved drafts survive reload and only exact acknowledgements remove them',async()=>{
  const {readQueue,writeQueue,applySyncResult}=await modulePromise;
  const values=new Map(),storage={getItem:key=>values.get(key),setItem:(key,value)=>values.set(key,value)};
  writeQueue(storage,identity,queue);
  assert.deepEqual(readQueue(storage,identity),queue);
  assert.deepEqual(readQueue(storage,{...identity,uid:8}),{});
  for(const result of [null,{status:'conflict'},{status:'submitted',id:99}])assert.deepEqual(applySyncResult(queue,12,result),queue);
  assert.deepEqual(applySyncResult(queue,12,{status:'submitted',id:12}),{});
  assert.equal(queue[12].rows[0].status,'present');
});
test('storage failures and corrupted drafts are reported instead of losing marks',async()=>{
  const {writeQueue,readQueue}=await modulePromise;
  assert.throws(()=>writeQueue({setItem(){throw Error('quota');}},identity,queue),/quota/);
  assert.throws(()=>readQueue({getItem:()=>'{bad'},identity));
  assert.throws(()=>readQueue({getItem:()=>JSON.stringify({12:{...roster,rows:[{id:9,status:'made-up'}]}})},identity));
  let replaced=false;
  const tooMany=Object.fromEntries(Array.from({length:101},(_,id)=>[id,{...roster,id}]));
  assert.throws(()=>writeQueue({setItem(){replaced=true;}},identity,tooMany));
  assert.equal(replaced,false,'A draft that cannot be reloaded must never replace saved marks');
});
