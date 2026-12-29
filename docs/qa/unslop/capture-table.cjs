// A direct list-view capture avoids accepting a table inside a previous form.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const path=require('node:path');
(async()=>{const mode=process.argv[2];assert(['before','after'].includes(mode));
 const base=process.env.UI_QA_URL,db=process.env.UI_QA_DB,password=process.env.UI_QA_PASSWORD;
 assert(base&&db&&password);const b=await chromium.launch({headless:true});
 try{const c=await b.newContext({viewport:{width:1440,height:1000},locale:'en-IN',timezoneId:'Asia/Kolkata',reducedMotion:'reduce'});
 const r=await c.request.post(base+'/web/session/authenticate',{data:{jsonrpc:'2.0',method:'call',params:{db,login:'advanced.owner.qa',password}}});assert((await r.json()).result?.uid);
 const p=await c.newPage();await p.goto(base+'/web#action=ideastone_campus_advanced.action_credit_award');
 await p.locator('.o_list_view .o_list_table').waitFor();await p.evaluate(()=>document.fonts.ready);
 assert.equal(await p.locator('.o_form_view').count(),0);
 await p.screenshot({path:path.join(__dirname,mode,'credits-table.png')});console.log(mode+': verified credits list captured');
 }finally{await b.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
