const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const base=process.env.ADVANCED_QA_URL||'http://127.0.0.1:18076';
const db=process.env.ADVANCED_QA_DB||'campus_advanced_qa',password=process.env.ADVANCED_QA_PASSWORD,out=process.env.ADVANCED_QA_OUT;
assert(password&&out,'Set ADVANCED_QA_PASSWORD and ADVANCED_QA_OUT. Use a disposable database.');
(async()=>{
  await fs.mkdir(out,{recursive:true});
  const browser=await chromium.launch({headless:true});
  const errors=[],checks=[];let page;
  try{
    async function login(login){
      const context=await browser.newContext({viewport:{width:1440,height:1000},locale:'en-GB',timezoneId:'Asia/Kolkata',reducedMotion:'reduce'});
      const response=await context.request.post(base+'/web/session/authenticate',{data:{jsonrpc:'2.0',method:'call',params:{db,login,password}}});
      assert((await response.json()).result?.uid,`QA login failed for ${login}`);return context;
    }
    async function raw(context,model,method,args=[],kwargs={}){
      const response=await context.request.post(`${base}/web/dataset/call_kw/${model}/${method}`,{data:{jsonrpc:'2.0',method:'call',params:{model,method,args,kwargs}}});
      return response.json();
    }
    async function rpc(context,model,method,args=[],kwargs={}){
      const data=await raw(context,model,method,args,kwargs);if(data.error)throw Error(data.error.data?.message||data.error.message);return data.result;
    }
    const owner=await login('advanced.owner.qa'),student=await login('services.student.qa'),peer=await login('services.peer.qa'),valuer=await login('advanced.valuer.qa'),mentor=await login('advanced.mentor.qa'),faculty=await login('services.faculty.qa');
    const ids=JSON.parse(await rpc(owner,'ir.config_parameter','get_param',['campus_development.qa.ids']));
    const read=async(model,id,fields)=>(await rpc(owner,model,'read',[[id],fields]))[0];
    const newPage=async context=>{const p=await context.newPage();p.setDefaultTimeout(60000);p.on('pageerror',error=>errors.push(error.message));return p;};
    page=await newPage(owner);
    for(const [action,model,id,file] of [
      ['schedule_plan','campus.schedule.plan',ids.schedule,'timetable.png'],['graduation_check','campus.graduation.check',ids.check,'graduation.png'],
      ['outcome_assessment','campus.outcome.assessment',ids.outcome,'outcomes.png'],['internship','campus.internship',ids.internship,'internship.png'],
      ['research_grant','campus.research.grant',ids.grant,'research.png'],['access_review','campus.access.review',ids.review,'access-review.png'],
      ['backup_policy','campus.backup.policy',ids.backup,'recovery.png']]){
      await page.goto(`${base}/web#action=ideastone_campus_advanced.action_${action}&model=${model}&id=${id}&view_type=form`);
      const marker={schedule_plan:'batch_id',graduation_check:'explanation',outcome_assessment:'report',internship:'employer',research_grant:'approved_budget',access_review:'role_snapshot',backup_policy:'configured'}[action];
      await page.locator(`.o_form_view .o_field_widget[name="${marker}"]`).waitFor({state:'attached'});await page.evaluate(()=>document.fonts.ready);
      assert.equal(await page.locator('.o_error_dialog').count(),0);
      await page.screenshot({path:out+'/'+file});
    }
    checks.push('All seven operational forms render without browser errors');
    if(process.argv.includes('--capture')){
      const s=await newPage(student);await s.goto(base+'/my/campus/growth');await s.getByRole('heading',{name:'My development',exact:true}).waitFor();
      await s.screenshot({path:out+'/student-development.png',fullPage:true});await s.setViewportSize({width:390,height:900});await s.screenshot({path:out+'/student-mobile.png',fullPage:true});
      const v=await newPage(valuer);await v.goto(`${base}/web#action=ideastone_campus_advanced.action_script_evaluation&model=campus.script.evaluation&id=${ids.script}&view_type=form`);await v.locator('.o_form_view').waitFor();await v.screenshot({path:out+'/anonymous-evaluation.png'});
      assert.deepEqual(errors,[]);console.log('Updated desktop, mobile and evaluator captures.');return;
    }
    const coe=await login('advanced.coe.qa');
    const coeOverview=await rpc(coe,'campus.dashboard','get_overview');
    assert.equal(coeOverview.faculty_modules.length,8);
    assert(coeOverview.faculty_modules.find(module=>module.key==='coe-results').items.some(item=>item.label==='Script evaluation'));
    const c=await newPage(coe);await c.goto(`${base}/web#action=ideastone_campus_advanced.action_script_evaluation&model=campus.script.evaluation&id=${ids.script}&view_type=form`);
    await c.locator('.o_form_view .o_field_widget[name=redacted_pdf]').waitFor({state:'attached'});
    await c.screenshot({path:out+'/controller-evaluation.png'});
    checks.push('Controller retains eight workspace sections with authorized evaluation tools in results');
    if(process.argv.includes('--coe-only')){assert.deepEqual(errors,[]);console.log('Controller navigation and evaluation form passed.');return;}
    await rpc(owner,'campus.schedule.plan','action_approve',[[ids.schedule]]);
    const official=await rpc(owner,'campus.schedule.slot','search_read',[[['plan_id','=',ids.schedule]]],{fields:['session_id']});
    assert.equal(official.length,3);assert(official.every(row=>row.session_id));
    await rpc(owner,'campus.schedule.plan','action_approve',[[ids.schedule]]);
    checks.push('Timetable review creates exactly three native sessions and tolerates a retry');
    const v=await newPage(valuer);
    await v.goto(`${base}/web#action=ideastone_campus_advanced.action_script_evaluation&model=campus.script.evaluation&id=${ids.script}&view_type=form`);
    await v.locator('.o_form_view').waitFor();
    assert.equal(await v.locator('.o_field_widget[name=student_id]').count(),0);
    assert.equal(await v.locator('.o_field_widget[name=original_pdf]').count(),0);
    assert((await raw(valuer,'campus.script.evaluation','read',[[ids.script],['student_id']])).error);
    assert((await raw(valuer,'campus.script.evaluation','search_count',[[['student_id','=',ids.student]]])).error);
    const forbidden=await valuer.request.get(`${base}/web/content/campus.script.evaluation/${ids.script}/original_pdf`);
    assert.notEqual(forbidden.status(),200);
    await v.screenshot({path:out+'/anonymous-evaluation.png'});
    if((await read('campus.script.evaluation',ids.script,['state'])).state==='assigned'){
      await rpc(valuer,'campus.script.evaluation','write',[[ids.script],{marks:65,feedback:'Rubric applied to each question; partial credit checked.'}]);
      await rpc(valuer,'campus.script.evaluation','action_submit',[[ids.script]]);
    }
    if((await read('campus.script.evaluation',ids.script,['state'])).state==='marked'){
      await rpc(owner,'campus.script.evaluation','write',[[ids.script],{moderation_marks:65,moderation_note:'Independent moderation confirms the question-level credit.'}]);
      await rpc(owner,'campus.script.evaluation','action_moderate',[[ids.script]]);
    }
    if((await read('campus.script.evaluation',ids.script,['state'])).state==='moderated')await rpc(owner,'campus.script.evaluation','action_apply',[[ids.script]]);
    assert.equal((await read('op.exam',ids.exam,['campus_state'])).campus_state,'published');
    checks.push('Evaluator identity/PDF/search isolation and independently moderated native result publication');
    const s=await newPage(student);await s.goto(base+'/my/campus/growth');
    await s.getByRole('heading',{name:'My development',exact:true}).waitFor();
    assert.match(await s.locator('#credits').innerText(),/3(?:\.0)?\s*\/\s*6(?:\.0)? credits/);
    assert(!(await s.content()).includes('PRIVATE QA FAMILY INFORMATION'));
    await s.screenshot({path:out+'/student-development.png',fullPage:true});
    const p=await newPage(peer);await p.goto(base+'/my/campus/growth');
    assert(!(await p.locator('#internships').innerText()).includes('Synthetic Engineering Labs'));
    const csrf=await p.locator('input[name=csrf_token]').first().inputValue();
    const spoof=await peer.request.post(base+'/my/campus/growth',{form:{csrf_token:csrf,action:'log',internship_id:String(ids.internship),week:'2026-01-05',hours:'1',work:'Cross-student attempt must fail.'}});
    assert((await spoof.text()).includes('not available to your student account'));
    checks.push('Student progress explains missing credits; peer cannot access or modify another internship');
    await rpc(faculty,'campus.internship.week','write',[[ids.week],{faculty_response:'Please add the reviewed project evidence and resubmit.'}]);
    await rpc(faculty,'campus.internship.week','action_return',[[ids.week]]);
    const week=await read('campus.internship.week',ids.week,['week_start']);
    const log=s.locator('form').filter({has:s.locator('input[name=action][value=log]')}).first();
    await log.locator('[name=week]').fill(week.week_start);await log.locator('[name=hours]').fill('40');await log.locator('[name=work]').fill('Revised the project evidence and documented the engineering methods used.');
    await Promise.all([s.waitForURL('**/my/campus/growth?saved=1'),log.getByRole('button',{name:'Submit weekly log'}).click()]);
    await rpc(faculty,'campus.internship.week','write',[[ids.week],{faculty_response:'Revised evidence and training hours verified.'}]);
    await rpc(faculty,'campus.internship.week','action_approve',[[ids.week]]);
    const feedback=await read('campus.internship',ids.internship,['feedback_url']);
    const employer=await browser.newContext();const e=await newPage(employer);
    // Use the QA server origin; a database copied from another preview may retain its base URL.
    const feedbackPath=new URL(feedback.feedback_url).pathname;
    await e.goto(base+feedbackPath);await e.locator('[name=feedback]').fill('Verified the practical project and professional conduct during the placement.');
    await Promise.all([e.waitForNavigation(),e.getByRole('button',{name:'Submit employer review'}).click()]);
    assert((await e.locator('body').innerText()).includes('feedback has been recorded'));
    assert.equal((await employer.request.get(base+feedbackPath)).status(),404);
    checks.push('Student resubmission, assigned faculty review and single-use employer review');
    const booking=s.locator('#mentors form').first();await booking.locator('[name=goal]').fill('Prepare for technical interviews and plan a portfolio project.');
    await Promise.all([s.waitForURL('**/my/campus/growth?saved=1'),booking.getByRole('button',{name:'Request appointment'}).click()]);
    const m=await newPage(mentor);await m.goto(base+'/my/campus/mentoring');
    await Promise.all([m.waitForURL('**/my/campus/mentoring?saved=1'),m.getByRole('button',{name:'Accept',exact:true}).first().click()]);
    assert.equal((await read('campus.mentoring.slot',ids.slot,['state'])).state,'booked');
    checks.push('Private college-verified alumni discovery, reservation and mentor acceptance');
    await s.goto(base+'/my/campus/growth');
    const recheck=s.locator('form').filter({has:s.locator('input[name=action][value=recheck]')}).first();
    await recheck.locator('[name=reason]').fill('Please review the partial-credit interpretation for question one.');
    await Promise.all([s.waitForURL('**/my/campus/growth?saved=1'),recheck.getByRole('button',{name:'Request revaluation'}).click()]);
    assert.equal(await rpc(owner,'campus.script.recheck','search_count',[[['script_id','=',ids.script],['student_id','=',ids.student]]]),1);
    await s.getByRole('button',{name:'Mark as read'}).first().click();
    assert.equal((await read('campus.mobile.notice',ids.notice,['state'])).state,'read');
    checks.push('Student revaluation request and private notification inbox');
    await s.goto(base+'/my/campus/devices');await s.locator('[name=label]').fill('QA Chromium laptop');
    await Promise.all([s.waitForNavigation(),s.getByRole('button',{name:'Request browser approval'}).click()]);
    const devices=await rpc(owner,'campus.trusted.device','search_read',[[['name','=','QA Chromium laptop']]],{fields:['id','user_id']});
    assert.equal(devices.length,1);const device=devices[0];
    await rpc(owner,'campus.trusted.device','action_approve',[[device.id]]);
    await rpc(owner,'res.users','write',[[device.user_id[0]],{campus_require_device:true}]);
    await s.goto(base+'/my/campus/growth');assert.equal(await s.getByRole('heading',{name:'My development',exact:true}).count(),1);
    const other=await login('services.student.qa');assert.equal((await other.request.get(base+'/my/campus/growth')).status(),403);
    const manifest=await (await student.request.get(base+'/my/campus/mobile.webmanifest')).json();assert.equal(manifest.scope,'/my/campus/');
    for(const icon of manifest.icons)assert.equal((await student.request.get(base+icon.src)).status(),200);
    await s.waitForFunction(async()=>Boolean(await navigator.serviceWorker.getRegistration('/my/campus/')));
    await student.setOffline(true);await s.goto(base+'/my/campus/growth?offline-proof=1');
    await s.getByRole('heading',{name:'You are offline'}).waitFor();
    assert(!(await s.content()).includes('Synthetic Engineering Labs'));await student.setOffline(false);
    await rpc(owner,'campus.trusted.device','action_revoke',[[device.id]]);
    assert.equal((await student.request.get(base+'/my/campus/growth')).status(),403);
    await rpc(owner,'res.users','write',[[device.user_id[0]],{campus_require_device:false}]);
    checks.push('Installable PWA manifest/icons, scoped offline fallback, approved-browser access and immediate revocation');
    await s.goto(base+'/my/campus/growth');await s.setViewportSize({width:390,height:900});await s.screenshot({path:out+'/student-mobile.png',fullPage:true});
    assert(await s.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Mobile page overflows');
    assert.deepEqual(errors,[]);
    await fs.writeFile(out+'/verification.json',JSON.stringify({passed:true,checks,errors},null,2));
    console.log(JSON.stringify({passed:true,checks},null,2));
  }catch(error){
    await fs.writeFile(out+'/failure.txt',error.stack||String(error));if(page)await page.screenshot({path:out+'/failure.png',fullPage:true}).catch(()=>{});throw error;
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
