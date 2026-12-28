const {chromium}=require('playwright');
const fs=require('node:fs/promises');
const assert=require('node:assert/strict');
const phase=process.argv[2]||'after',out=process.env.FILTERS_QA_OUT,base=process.env.QA_URL;
const database=process.env.QA_DB,loginName=process.env.QA_LOGIN||'admin',password=process.env.QA_PASSWORD;
assert(['before','after'].includes(phase)&&out);
assert(base&&database&&password,'Set QA_URL, QA_DB, QA_PASSWORD and FILTERS_QA_OUT for a disposable QA database.');
(async()=>{
  await fs.mkdir(out,{recursive:true});
  const browser=await chromium.launch({headless:true});
  try{
    const context=await browser.newContext({viewport:{width:1440,height:1000},locale:'en-GB',timezoneId:'Asia/Kolkata',reducedMotion:'reduce'});
    const login=await context.request.post(base+'/web/session/authenticate',{data:{jsonrpc:'2.0',method:'call',params:{db:database,login:loginName,password}}});
    assert((await login.json()).result?.uid);
    const page=await context.newPage();page.setDefaultTimeout(45000);
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    await page.goto(base+'/web#action=ideastone_erp.action_dashboard&owner_from=2026-12-02&owner_to=2026-12-03');
    await page.locator('.admin_overview .kpi').first().waitFor();
    await page.evaluate(()=>document.fonts.ready);
    const launch=page.getByRole('button',{name:'Filters',exact:true});
    const modal=page.locator('.admin_filter_dialog');
    const from=page.locator('#admin_from'),through=page.locator('#admin_to'),year=page.locator('#admin_year');
    const apply=modal.getByRole('button',{name:'Apply filters',exact:true});
    const cancel=modal.getByRole('button',{name:'Cancel',exact:true});
    const metricsResponse=()=>{
      const pending=page.waitForResponse(r=>r.url().includes('/campus.dashboard/get_owner_metrics'));
      pending.catch(()=>{});
      return pending;
    };
    const open=async()=>{await launch.click();await modal.waitFor();};
    const close=async()=>{await cancel.click();await modal.waitFor({state:'hidden'});};
    const result={phase,errors};
    await open();
    assert.equal(await from.inputValue(),'2026-12-02');assert.equal(await through.inputValue(),'2026-12-03');
    await modal.screenshot({path:out+`/${phase}-desktop.png`});
    result.desktop=await modal.boundingBox();
    if(phase==='after'){
      const originalURL=page.url();
      await from.fill('2026-12-04');await close();assert.equal(page.url(),originalURL);
      await open();assert.equal(await from.inputValue(),'2026-12-02');await page.keyboard.press('Escape');await modal.waitFor({state:'hidden'});
      await open();await modal.getByRole('button',{name:'Close',exact:true}).click();await modal.waitFor({state:'hidden'});
      await open();await from.fill('');await apply.click();assert(await modal.isVisible());assert(await from.evaluate(el=>el.validity.valueMissing));
      await from.fill('2026-12-05');
      let response=metricsResponse();
      await apply.click();assert((await (await response).json()).error);await modal.getByRole('alert').waitFor();
      assert(await apply.isEnabled());
      await from.fill('2026-12-02');
      const firstYear=await year.locator('option').evaluateAll(options=>options.find(o=>o.value)?.value);
      assert(firstYear,'QA academic year missing');await year.selectOption(firstYear);
      response=metricsResponse();
      let release;
      const gate=new Promise(resolve=>{release=resolve;});
      await page.route('**/web/dataset/call_kw/campus.dashboard/get_owner_metrics',async route=>{await gate;await route.continue();},{times:1});
      try{
        await apply.click();
        await page.locator('#admin_from:disabled').waitFor();
        for(const control of [from,through,year,apply,cancel])assert(await control.isDisabled(),'Controls must be disabled while applying');
      }finally{release();}
      let applied=await response;assert(!(await applied.json()).error);await modal.waitFor({state:'hidden'});
      assert.equal(String(applied.request().postDataJSON().params.args[0].year_id),firstYear);
      await open();assert.equal(await year.inputValue(),firstYear);await through.fill('2026-12-04');await from.focus();
      response=metricsResponse();
      await page.keyboard.press('Control+Enter');applied=await response;assert(!(await applied.json()).error);await modal.waitFor({state:'hidden'});
      assert.equal(applied.request().postDataJSON().params.args[0].date_to,'2026-12-04');
      await open();await year.selectOption('');response=metricsResponse();
      await apply.click();applied=await response;assert(!(await applied.json()).error);await modal.waitFor({state:'hidden'});
      assert.equal(applied.request().postDataJSON().params.args[0].year_id,'');
      await open();assert.equal(await year.inputValue(),'');await close();
      result.viewports=[];
      for(const width of [1920,1440,768,390,320]){
        await page.setViewportSize({width,height:1000});await open();
        const bounds=await modal.boundingBox();const a=await from.boundingBox(),b=await through.boundingBox(),y=await year.boundingBox();
        const primary=await apply.boundingBox(),secondary=await cancel.boundingBox();
        assert(bounds&&a&&b&&y&&primary&&secondary);
        if(width>=768)assert(bounds.width<=592&&bounds.width>=550);
        if(width>=360)assert(Math.abs(a.y-b.y)<2,'Date fields did not share a row');
        assert(y.y>=Math.max(a.y+a.height,b.y+b.height)+8,'Academic year did not occupy a second row');
        assert(Math.abs(primary.x-y.x)<2&&Math.abs(secondary.x+secondary.width-y.x-y.width)<2,`Footer alignment at ${width}: ${JSON.stringify({primary,secondary,year:y})}`);
        assert(primary.width>=secondary.width*1.8,'Actions did not use the approved proportions');
        assert(primary.height>=44&&secondary.height>=44);
        assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
        assert(await modal.evaluate(el=>el.scrollWidth<=el.clientWidth+1),'Dialog overflows');
        result.viewports.push({width,modalWidth:bounds.width,modalHeight:bounds.height,primaryWidth:primary.width,cancelWidth:secondary.width});
        if(width===390)await modal.screenshot({path:out+'/after-mobile.png'});
        await close();
      }
      assert.deepEqual(errors,[]);result.passed=true;
      result.checks=['Cancel discards edits','Escape and Close','Required date validation','Invalid range recovery','Busy controls disabled','Date/year RPC payload','Saved filters restored','Ctrl+Enter submission','All academic years reset','Responsive layout and full-width actions'];
    }
    await fs.writeFile(out+`/${phase}.json`,JSON.stringify(result,null,2));console.log(JSON.stringify(result));
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
