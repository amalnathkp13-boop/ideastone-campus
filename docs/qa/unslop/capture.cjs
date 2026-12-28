const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const base=process.env.UI_QA_URL||'http://127.0.0.1:18076';
const db=process.env.UI_QA_DB||'campus_advanced_qa';
const password=process.env.UI_QA_PASSWORD;
const mode=process.argv[2]||'before';
assert(['before','after'].includes(mode)&&password,'Choose before/after and provide UI_QA_PASSWORD for a disposable database.');
const out=path.join(__dirname,mode);
(async()=>{
  await fs.mkdir(out,{recursive:true});
  const browser=await chromium.launch({headless:true});
  const errors=[],screens=[],metrics={};
  try{
    const login=async login=>{
      const context=await browser.newContext({viewport:{width:1440,height:1000},locale:'en-IN',timezoneId:'Asia/Kolkata',reducedMotion:'reduce'});
      const response=await context.request.post(base+'/web/session/authenticate',{data:{jsonrpc:'2.0',method:'call',params:{db,login,password}}});
      assert((await response.json()).result?.uid,`Login failed: ${login}`);return context;
    };
    const rpc=async(context,model,method,args=[],kwargs={})=>{
      const response=await context.request.post(base+`/web/dataset/call_kw/${model}/${method}`,{data:{jsonrpc:'2.0',method:'call',params:{model,method,args,kwargs}}});
      const result=await response.json();if(result.error)throw Error(result.error.data?.message||result.error.message);return result.result;
    };
    const pageFor=async context=>{const page=await context.newPage();page.setDefaultTimeout(60000);page.on('pageerror',e=>errors.push(e.message));return page;};
    const owner=await login('advanced.owner.qa'),student=await login('services.student.qa');
    const ids=JSON.parse(await rpc(owner,'ir.config_parameter','get_param',['campus_development.qa.ids']));
    const capture=async(page,name,selector)=>{
      await page.locator(selector).waitFor({state:'visible'});
      await page.evaluate(()=>document.fonts.ready);
      await page.screenshot({path:path.join(out,name+'.png')});screens.push(name);
      metrics[name]=await page.evaluate(()=>({width:innerWidth,documentWidth:document.documentElement.scrollWidth,
        title:document.querySelector('h1')?.textContent.trim(),headings:[...document.querySelectorAll('h1,h2')].filter(el=>el.getClientRects().length).slice(0,6).map(el=>({text:el.textContent.trim(),size:getComputedStyle(el).fontSize,weight:getComputedStyle(el).fontWeight}))}));
      assert(metrics[name].documentWidth<=metrics[name].width+1,`${name}: document overflow`);
      assert.equal(await page.locator('.o_error_dialog').count(),0,`${name}: Odoo error dialog`);
    };
    const page=await pageFor(owner);
    await page.goto(base+'/web#action=ideastone_erp.action_dashboard');
    await page.locator('.admin_overview .kpi-value').first().waitFor();
    await capture(page,'dashboard-desktop','.admin_overview .kpis');
    const before=await page.locator('.admin_overview .kpi-value').allTextContents();
    await page.getByRole('button',{name:'Filters',exact:true}).click();
    await capture(page,'report-filters','.admin_filter_dialog');
    await page.getByRole('button',{name:'Cancel',exact:true}).click();
    assert.deepEqual(await page.locator('.admin_overview .kpi-value').allTextContents(),before,'Cancel changed dashboard values');
    if(process.argv.includes('--dashboard-only')){
      assert.equal(mode,'after');
      const palette=await page.locator('.kpis > .kpi').evaluateAll(cards=>cards.map(card=>({
        background:getComputedStyle(card).backgroundColor,
        text:getComputedStyle(card.querySelector('.kpi-meta')).color,
        iconBackground:getComputedStyle(card.querySelector('.kpi-icon')).backgroundColor,
        iconWidth:getComputedStyle(card.querySelector('.kpi-icon')).width,
        numberWeight:getComputedStyle(card.querySelector('.kpi-value')).fontWeight,
        value:card.querySelector('.kpi-value').textContent,
      })));
      assert.equal(palette.length,8);
      assert(palette.every(card=>card.background==='rgb(255, 255, 255)'&&card.numberWeight==='700'&&card.iconWidth==='32px'),'Reference card typography or white surfaces did not load');
      assert(new Set(palette.map(card=>card.iconBackground)).size>=4,'Pastel icon badges did not load');
      const fleet=await page.locator('.fleet-owner-grid article').evaluateAll(tiles=>tiles.map(tile=>({background:getComputedStyle(tile).backgroundColor,text:getComputedStyle(tile).color})));
      assert.equal(new Set(fleet.map(tile=>tile.background)).size,4,'Fleet tile colours did not load');
      const region=await page.locator('.owner-performance-head').boundingBox();
      await page.screenshot({path:path.join(out,'dashboard-details.png'),clip:{x:Math.floor(region.x),y:Math.floor(region.y),width:Math.floor(region.width),height:Math.floor(1000-region.y)}});
      await page.setViewportSize({width:390,height:900});
      await capture(page,'dashboard-mobile','.admin_overview .kpis');
      assert.deepEqual(errors,[]);
      await fs.writeFile(path.join(out,'dashboard-verification.json'),JSON.stringify({passed:true,screens,metrics,palette,fleet,errors},null,2));
      console.log('Reference dashboard: typography, pastel badges, fleet colours, desktop, mobile and filter cancel passed.');
      return;
    }
    await page.goto(`${base}/web#action=ideastone_campus_advanced.action_internship&model=campus.internship&id=${ids.internship}&view_type=form`);
    await capture(page,'internship-form','.o_field_widget[name=employer]');
    const credits=await pageFor(owner);
    await credits.goto(base+'/web#action=ideastone_campus_advanced.action_credit_award');
    await capture(credits,'credits-table','.o_list_view .o_list_table');
    assert.equal(await credits.locator('.o_form_view').count(),0,'Credits capture still shows a form');
    await credits.close();
    const s=await pageFor(student);
    assert.equal((await s.goto(base+'/my/campus/growth')).status(),200,'Development page failed to render');
    await capture(s,'student-development-desktop','#credits');
    assert(!(await s.content()).includes('PRIVATE QA FAMILY INFORMATION'));
    await s.setViewportSize({width:390,height:900});
    await capture(s,'student-development-mobile','#credits');
    await s.goto(base+'/my/campus/student/dashboard');
    await capture(s,'student-dashboard-mobile','.student_welcome');
    await s.setViewportSize({width:1440,height:1000});
    await capture(s,'student-dashboard-desktop','.student_welcome');
    await page.goto(base+'/web#action=ideastone_erp.action_dashboard');
    await page.locator('.admin_overview .kpi-value').first().waitFor();
    await page.setViewportSize({width:390,height:900});
    await capture(page,'dashboard-mobile','.admin_overview .kpis');
    if(mode==='after'){
      await s.goto(base+'/my/campus/growth');
      assert.equal(await s.locator('header#top').count(),0,'Public website navigation remains in the student workspace');
      const progress=s.getByRole('progressbar').first();await progress.waitFor();
      const value=Number(await progress.getAttribute('aria-valuenow')),maximum=Number(await progress.getAttribute('aria-valuemax'));
      assert(value>=0&&maximum>0&&value<=maximum,'Credit progress has no valid accessible values');
      const width=await progress.locator('span').evaluate(el=>el.getBoundingClientRect().width/el.parentElement.getBoundingClientRect().width*100);
      assert(Math.abs(width-value/maximum*100)<1,'Progress fill disagrees with verified credits');
      await s.setViewportSize({width:390,height:900});
      const bad=await s.locator('#internships form').first().locator('[name=hours]').evaluate(el=>{el.value='81';return el.validity.rangeOverflow;});
      assert(bad,'Weekly-log hour validation was lost');
      await s.locator('#internships form').first().locator('[name=hours]').fill('');
    }
    assert.deepEqual(errors,[]);
    await fs.writeFile(path.join(out,'verification.json'),JSON.stringify({passed:true,mode,screens,metrics,errors},null,2));
    await fs.rm(path.join(out,'failure.txt'),{force:true});
    console.log(JSON.stringify({passed:true,mode,screens},null,2));
  }catch(error){await fs.writeFile(path.join(out,'failure.txt'),error.stack||String(error));throw error;}
  finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
