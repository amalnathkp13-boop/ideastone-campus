const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const base=process.env.SERVICES_QA_URL||'http://127.0.0.1:18075';
const db=process.env.SERVICES_QA_DB||'campus_services_qa',password=process.env.SERVICES_QA_PASSWORD,out=process.env.SERVICES_QA_OUT;
assert(password&&out,'Set SERVICES_QA_PASSWORD and SERVICES_QA_OUT. Use a disposable QA database.');
(async()=>{
  await fs.mkdir(out,{recursive:true});
  const browser=await chromium.launch({headless:true});
  const errors=[],checks=[];let page;
  try{
    async function login(name){
      const context=await browser.newContext({viewport:{width:1440,height:1000},locale:'en-GB',timezoneId:'Asia/Kolkata',reducedMotion:'reduce'});
      const r=await context.request.post(base+'/web/session/authenticate',{data:{jsonrpc:'2.0',method:'call',params:{db,login:name,password}}});
      assert((await r.json()).result?.uid,'QA login failed');return context;
    }
    async function rpc(context,model,method,args=[],kwargs={}){
      const r=await context.request.post(`${base}/web/dataset/call_kw/${model}/${method}`,{data:{jsonrpc:'2.0',method:'call',params:{model,method,args,kwargs}}});
      const data=await r.json();if(data.error)throw Error(data.error.data?.message||data.error.message);return data.result;
    }
    const owner=await login('services.owner.qa'),student=await login('services.student.qa'),peer=await login('services.peer.qa'),faculty=await login('services.faculty.qa');
    const ids=JSON.parse(await rpc(owner,'ir.config_parameter','get_param',['campus_services.qa.ids']));
    const read=async(model,id,fields)=> (await rpc(owner,model,'read',[[id],fields]))[0];
    const newPage=async context=>{const p=await context.newPage();p.setDefaultTimeout(60000);p.on('pageerror',e=>errors.push(e.message));return p;};
    page=await newPage(owner);
    async function form(action,model,id){
      await page.goto(`${base}/web#action=ideastone_campus_services.${action}&model=${model}&id=${id}&view_type=form`);
      const field={'campus.accreditation.evidence':'metric_code','campus.bank.entry':'register_number','campus.scholarship.application':'requested_amount','campus.document.issue':'body'}[model];
      await page.locator(`.o_form_view .o_field_widget[name="${field}"]`).waitFor();await page.evaluate(()=>document.fonts.ready);
    }
    if(process.argv.includes('--capture')){
      const applications=await rpc(owner,'campus.scholarship.application','search_read',[[['scheme_id','=',ids.scheme],['student_id','=',ids.student]]],{fields:['id']});
      for(const [action,model,id,file] of [
        ['action_evidence','campus.accreditation.evidence',ids.evidence,'evidence.png'],
        ['action_bank','campus.bank.entry',ids.bank,'bank-reconciliation.png'],
        ['action_scholarships','campus.scholarship.application',applications[0].id,'scholarship-office.png'],
        ['action_documents','campus.document.issue',ids.document,'verified-document.png']]){
        await form(action,model,id);await page.screenshot({path:out+'/'+file});
      }
      const p=await newPage(faculty);await p.goto(base+'/web#action=ideastone_campus_services.action_offline_attendance');await p.locator('.campus-offline').waitFor();
      await p.locator('#offline-sheet').selectOption(String(ids.sheets[1]));await p.locator('.offline-controls .btn-outline-primary').click();await p.locator('.roster-row select').first().waitFor();
      await p.screenshot({path:out+'/attendance-english.png'});await faculty.setOffline(true);await p.locator('.roster-row select').first().selectOption('absent');
      await p.setViewportSize({width:390,height:900});
      for(const [language,file] of [['ta','attendance-tamil-mobile.png'],['hi','attendance-hindi-mobile.png']]){await p.locator('#offline-language').selectOption(language);await p.screenshot({path:out+'/'+file});}
      assert.deepEqual(errors,[]);console.log('Captured updated desktop and language screenshots.');return;
    }
    await form('action_evidence','campus.accreditation.evidence',ids.evidence);
    await page.screenshot({path:out+'/evidence.png'});
    if((await read('campus.accreditation.evidence',ids.evidence,['state'])).state!=='approved'){
      await rpc(owner,'campus.accreditation.evidence','write',[[ids.evidence],{review_note:'Enrolment source and supporting document reviewed.'}]);
      await rpc(owner,'campus.accreditation.evidence','action_approve',[[ids.evidence]]);
    }
    assert.equal((await read('campus.accreditation.evidence',ids.evidence,['state','source_count'])).source_count,2);
    const archive=await rpc(owner,'campus.accreditation.evidence','action_export',[[ids.evidence]]);
    const exported=await read('campus.services.export',archive.res_id,['file']);assert.equal(Buffer.from(exported.file,'base64').subarray(0,2).toString(),'PK');
    checks.push('Evidence review, source count and ZIP export');
    await form('action_bank','campus.bank.entry',ids.bank);
    if((await read('campus.bank.entry',ids.bank,['state'])).state!=='matched'){
      await page.getByRole('button',{name:'Post & reconcile receipt',exact:true}).click();
      await page.locator('.o_dialog .btn-primary').click();
    }
    await page.locator('.o_form_view').waitFor();
    await page.waitForFunction(()=>document.querySelector('.o_field_widget[name="payment_id"]')?.textContent.trim());
    assert.equal((await read('campus.bank.entry',ids.bank,['state'])).state,'matched');
    assert.equal((await read('account.move',ids.invoice,['amount_residual'])).amount_residual,4000);
    await page.screenshot({path:out+'/bank-reconciliation.png'});
    checks.push('Reviewed UPI credit posts one native receipt and reduces the invoice balance');
    const studentPage=await newPage(student);
    await studentPage.goto(base+'/my/campus/scholarships');
    await studentPage.locator('#scheme').selectOption(String(ids.scheme));await studentPage.locator('#amount').fill('500');
    await studentPage.locator('#purpose').fill('Support for tuition and learning materials.');
    await studentPage.getByRole('button',{name:'Submit application',exact:true}).click();
    await studentPage.getByText('Application submitted for college review.',{exact:true}).waitFor();
    await studentPage.screenshot({path:out+'/student-scholarships.png'});
    const apps=await rpc(owner,'campus.scholarship.application','search_read',[[['scheme_id','=',ids.scheme],['student_id','=',ids.student]]],{fields:['id','state']});assert.equal(apps.length,1);
    if(apps[0].state==='submitted'){
      await rpc(owner,'campus.scholarship.application','write',[[apps[0].id],{fee_id:ids.fee,sanction_amount:500,review_note:'Student eligibility and tuition verified.'}]);
      await rpc(owner,'campus.scholarship.application','action_approve',[[apps[0].id]]);
    }
    const peerPage=await newPage(peer);await peerPage.goto(base+'/my/campus/scholarships');assert.equal(await peerPage.locator('table tbody tr').count(),0);
    await assert.rejects(rpc(student,'campus.bank.entry','search_read',[[]]));
    await form('action_scholarships','campus.scholarship.application',apps[0].id);await page.screenshot({path:out+'/scholarship-office.png'});
    checks.push('Student application, office sanction and peer/finance isolation');
    await form('action_documents','campus.document.issue',ids.document);
    if((await read('campus.document.issue',ids.document,['state'])).state==='draft'){
      await page.getByRole('button',{name:'Issue reviewed PDF',exact:true}).click();await page.locator('.o_dialog .btn-primary').click();
    }
    await page.locator('.o_field_widget[name="document"] a').first().waitFor();
    const doc=await read('campus.document.issue',ids.document,['state','token','document']);assert.equal(doc.state,'issued');assert(Buffer.from(doc.document,'base64').subarray(0,5).equals(Buffer.from('%PDF-')));
    await fs.writeFile(out+'/sample-issued-document.pdf',Buffer.from(doc.document,'base64'));
    await page.screenshot({path:out+'/verified-document.png'});
    const anonymous=await browser.newContext();const verification=await anonymous.newPage();
    await verification.goto(base+'/campus/document/verify/'+doc.token);await verification.getByText('Valid issued document',{exact:true}).waitFor();
    assert(!(await verification.locator('main').innerText()).includes('QA Asha'));
    await verification.screenshot({path:out+'/document-verification.png'});
    checks.push('Issued PDF and anonymous verification without student identity');
    const attendance=await newPage(faculty);await attendance.goto(base+'/web#action=ideastone_campus_services.action_offline_attendance');
    await attendance.locator('.campus-offline').waitFor();await attendance.locator('#offline-sheet').selectOption(String(ids.sheets[0]));await attendance.locator('.offline-controls .btn-outline-primary').click();
    await attendance.locator('.roster-row select').first().waitFor();await attendance.screenshot({path:out+'/attendance-english.png'});
    await faculty.setOffline(true);await attendance.locator('.roster-row select').first().selectOption('absent');
    await attendance.locator('#offline-language').selectOption('ta');await attendance.setViewportSize({width:390,height:900});await attendance.screenshot({path:out+'/attendance-tamil-mobile.png'});
    await attendance.locator('#offline-language').selectOption('hi');await attendance.screenshot({path:out+'/attendance-hindi-mobile.png'});
    assert(await attendance.locator('.campus-offline').evaluate(el=>el.scrollWidth<=el.clientWidth+1),'Offline screen overflows on mobile');
    await faculty.setOffline(false);await attendance.locator('.offline-controls .btn-primary').click();
    await attendance.waitForFunction(()=>!document.querySelector('.roster-row select'));
    assert.equal((await read('op.attendance.sheet',ids.sheets[0],['state'])).state,'done');
    await attendance.locator('#offline-language').selectOption('en');await attendance.locator('#offline-sheet').selectOption(String(ids.sheets[1]));await attendance.locator('.offline-controls .btn-outline-primary').click();await attendance.locator('.roster-row select').first().waitFor();
    await attendance.locator('.roster-row select').first().selectOption('absent');
    const saved=await rpc(owner,'op.attendance.line','search_read',[[['attendance_id','=',ids.sheets[1]]]],{fields:['id'],order:'id'});
    await rpc(owner,'op.attendance.line','write',[[saved[0].id],{campus_status:'late'}]);
    await attendance.locator('.offline-controls .btn-primary').click();await attendance.locator('.campus-offline .alert-danger').waitFor();
    assert.equal(await attendance.locator('.roster-row select').first().inputValue(),'absent');
    assert.equal((await read('op.attendance.line',saved[0].id,['campus_status'])).campus_status,'late');
    checks.push('Offline marks retained, three languages, mobile layout, reconnect submission and conflict without overwrite');
    await rpc(owner,'campus.document.issue','write',[[ids.document],{revoke_reason:'Synthetic QA revocation check'}]);await rpc(owner,'campus.document.issue','action_revoke',[[ids.document]]);
    await verification.reload();await verification.getByText('Document revoked — do not accept',{exact:true}).waitFor();
    checks.push('Document revocation updates public validity');
    assert.deepEqual(errors,[]);
    await fs.writeFile(out+'/result.json',JSON.stringify({passed:true,checks,pageErrors:errors},null,2));console.log(JSON.stringify({passed:true,checks,pageErrors:errors}));
  }catch(error){if(page)await page.screenshot({path:out+'/failure.png'}).catch(()=>{});await fs.writeFile(out+'/failure.txt',error.stack||String(error));throw error;}
  finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
