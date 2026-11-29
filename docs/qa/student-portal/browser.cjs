// Real authenticated Odoo pages on the disposable CI database; no mocked records.
const {chromium} = require('playwright');
const {assertCampusTheme} = require('../campus-theme.cjs');
const fs = require('node:fs/promises');
const path = require('node:path');
const assert = require('node:assert/strict');
const base = 'http://127.0.0.1:18069';
const out = process.env.STUDENT_QA_OUT;
if (!out || !process.env.STUDENT_QA_PASSWORD) throw Error('Disposable CI configuration required');
async function rpc(page, model, method, args=[], kwargs={}) {
    const data = await page.evaluate(async ({model,method,args,kwargs}) => (await fetch(`/web/dataset/call_kw/${model}/${method}`, {
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({jsonrpc:'2.0',method:'call',params:{model,method,args,kwargs}})
    })).json(),{model,method,args,kwargs});
    if(data.error) throw Error(data.error.data?.message || data.error.message);
    return data.result;
}
async function login(page, name) {
    await page.goto(base+'/web/login?db=ci');
    await page.locator('input[name=login]').fill(name);
    await page.locator('input[name=password]').fill(process.env.STUDENT_QA_PASSWORD);
    // Wait for the login POST to finish before navigating elsewhere; navigating early cancels it.
    await Promise.all([page.waitForURL(url=>!url.pathname.startsWith('/web/login')), page.locator('button[type=submit]').click()]);
}
async function visit(page, section) {
    // Submodules such as Green Card live in a module's top navigation, not the sidebar.
    const sidebarLink=page.locator(`.student_sidebar a[href*="/student/${section}"]`);
    if(await sidebarLink.count()) await sidebarLink.click();
    else {
        const parent=section==='green-card'?'attendance':null;
        if(parent) await visit(page,parent);
        await page.locator(`.student_subnav a[href*="/student/${section}"]`).first().click();
    }
    await page.waitForURL(new RegExp(`/student/${section}`));
    const content=section==='lms'?page.frameLocator('#student_learning_studio'):page;
    await content.locator('#student_main h1:visible').waitFor();
    assert.equal(await page.locator('.student_network_error:visible').count(),0);
}
async function snapshot(page) {return rpc(page,'campus.student.portal','snapshot');}
async function save(page, control) {
    const previous=await page.locator('#campus_student_workspace').elementHandle();
    try {
        await control.click();
        await page.waitForFunction(element=>!element.isConnected,previous);
        await page.getByText('Your changes have been saved.',{exact:true}).waitFor();
    } finally {await previous.dispose();}
}
(async()=>{
    await fs.mkdir(out,{recursive:true});
    const browser=await chromium.launch({headless:true});
    const context=await browser.newContext({viewport:{width:1440,height:1000},reducedMotion:'reduce'});
    const page=await context.newPage();
    page.setDefaultTimeout(60000);
    const errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    try {
        await login(page,'student.ui.qa');
        await page.waitForURL(/\/my\/campus/);
        if(await page.getByText('500: Internal Server Error',{exact:true}).count()) throw Error('Student landing returned a server error');
        await page.getByRole('heading',{name:'Student Dashboard',exact:true}).waitFor();
        const initial=await snapshot(page);
        assert.equal(initial.fees.assessed,500); assert.equal(initial.fees.paid,400); assert.equal(initial.fees.due,100);
        assert.equal(initial.attendance.rate,100); assert.equal(initial.results.length,1); assert.equal(initial.results[0].marks,75);
        assert.equal(await page.locator('.student_dashboard .student_stat').count(),4);
        assert.equal(await page.locator('.student_filters').count(),0);
        assert.equal(await page.locator('.student_page_heading h1').evaluate(element=>getComputedStyle(element).fontWeight),'780');
        assert.equal(await page.locator('.student_dashboard .student_chart_row .student_progress span').first().evaluate(element=>getComputedStyle(element).backgroundColor),'rgb(54, 183, 120)');
        assert.equal(await page.locator('.student_dashboard .student_notice_tag.event').first().evaluate(element=>getComputedStyle(element).backgroundColor),'rgb(232, 248, 239)');
        assert.equal(await page.locator('.student_dashboard .student_notice_row .student_dot.red').first().evaluate(element=>getComputedStyle(element).backgroundColor),'rgb(227, 92, 80)');
        assert.equal(await page.locator('.campus_owner_actions,.o_menu_systray,.campus_owner_stat').count(),0);
        assert(!await page.locator('#student_main').innerText().then(s=>s.includes('PRIVATE STAFF ONLY')));
        const cache=await page.request.get(base+'/my/campus/student/dashboard');
        assert.match(cache.headers()['cache-control'],/no-store/);
        await assertCampusTheme(page);
        await page.screenshot({path:path.join(out,'student-dashboard-1440.png'),fullPage:true});
        await page.locator('.student_dashboard_grid section').first().evaluate(element=>element.scrollIntoView({block:'start'}));
        await assertCampusTheme(page);
        await page.screenshot({path:path.join(out,'student-dashboard-details-1440.png')});
        await page.evaluate(()=>{document.getElementById('wrapwrap')?.scrollTo({top:0});window.scrollTo(0,0);});
        const routes=initial.navigation.map(item=>item[0]);
        for(const route of routes) await visit(page,route);
        await page.locator('.account_view').waitFor();
        assert.equal(await page.getByRole('switch').count(),3);
        assert.equal(await page.locator('.account_view h1').evaluate(el=>getComputedStyle(el).fontSize),'26px');
        assert.match(await page.locator('.account_view h1').evaluate(el=>getComputedStyle(el).fontFamily),/Inter/);
        assert.equal(await page.locator('.account_view h2').first().evaluate(el=>getComputedStyle(el).fontSize),'17px');
        assert.equal(await page.locator('#student_account_security a[href="/my/security"]').count(),1);
        for(const width of [320,390,768,1440]) {
            await page.setViewportSize({width,height:1000});
            assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),`Account page overflows at ${width}`);
        }
        await page.locator('#student_notice_badge').uncheck();
        await page.locator('#student_academic_reminders').uncheck();
        await page.locator('#student_compact_cards').check();
        await save(page,page.getByRole('button',{name:'Save preferences',exact:true}));
        await page.reload({waitUntil:'load'});
        await page.locator('.account_view').waitFor();
        assert.equal(await page.locator('#student_preferences_form input:checked').count(),1);
        assert.equal(await page.locator('#student_main').getAttribute('data-compact'),'true');
        assert.equal(await page.locator('.account_view .panel').first().evaluate(el=>getComputedStyle(el).paddingTop),'16px');
        await visit(page,'dashboard');
        assert.equal(await page.locator('.student_assistant').count(),0);
        assert.equal(await page.getByRole('heading',{name:'Upcoming examinations',exact:true}).count(),0);
        await visit(page,'account');
        await save(page,page.getByRole('button',{name:'Reset',exact:true}));
        const preferences=await snapshot(page);
        assert.equal(preferences.notice_badge,true);
        assert.equal(preferences.account_ui.academic_reminders,true);
        assert.equal(preferences.account_ui.compact_cards,false);
        await visit(page,'exams');
        assert.equal(await page.locator('.exam_result_row').count(),initial.results.length);
        assert.equal(await page.locator('.student_sidebar .student_nav_link.active').count(),1);
        await page.locator('.student_subnav').getByRole('link',{name:'My results',exact:true}).click();
        assert(await page.locator('#student_results').isVisible());
        assert.equal(await page.locator('.exam_result_row:visible').count(),initial.results.length);
        assert.equal(await page.locator('.exam_grade.good').first().evaluate(element=>getComputedStyle(element).color),'rgb(14, 134, 100)');
        await page.locator('[data-exam-filter="subject"]').selectOption(initial.results[0].code);
        await page.locator('[data-exam-apply]').click();
        assert.equal(await page.locator('.exam_result_row:visible').count(),1);
        await page.locator('[data-exam-reset]').click();
        assert.equal(await page.locator('.exam_result_row:visible').count(),initial.results.length);
        await page.setViewportSize({width:390,height:844});
        for (const label of ['My results','Question papers','Exam applications','Exam certificates']) {
            await page.locator('.student_subnav').getByRole('link',{name:label,exact:true}).click();
            assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),`${label} overflows phone viewport`);
        }
        await page.setViewportSize({width:1440,height:1000});
        await visit(page,'academics');
        assert.equal(await page.locator('.academic_metric:visible').count(),3);
        await page.locator('.student_subnav').getByRole('link',{name:'Subjects',exact:true}).click();
        assert.equal(await page.locator('.academic_subject_row:visible').count(),initial.subjects.length);
        await page.locator('.academic_search').fill(initial.subjects[0].code);
        assert.equal(await page.locator('.academic_subject_row:visible').count(),1);
        await page.getByRole('button',{name:'View details'}).click();
        assert.equal(await page.locator('.academic_subject_detail:visible').count(),1);
        await page.locator('.student_subnav').getByRole('link',{name:'Learning materials',exact:true}).click();
        assert.equal(await page.locator('.academic_resources .academic_resource:visible').count(),initial.materials.length);
        assert.equal(await page.locator('.academic_resources .academic_status.good').first().evaluate(element=>getComputedStyle(element).color),'rgb(14, 134, 100)');
        await page.setViewportSize({width:390,height:844});
        for (const label of ['Staff & Subjects','My Previous Academic Info','Student Choice Electives']) {
            await page.locator('.student_subnav').getByRole('link',{name:label,exact:true}).click();
            await page.getByRole('heading',{name:label,exact:true,level:1}).waitFor();
            assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),`${label} overflows phone viewport`);
        }
        await page.setViewportSize({width:1440,height:1000});
        await visit(page,'timetable');
        assert.equal(await page.locator('.timetable_stat:visible').count(),4);
        assert.equal(await page.locator('.timetable_class:visible').count(),initial.timetable.week.length);
        await page.getByRole('button',{name:'Today',exact:true}).click();
        assert.equal(await page.locator('.timetable_agenda_item:visible').count(),initial.timetable.week.filter(row=>row.day===initial.today_iso).length);
        await page.getByRole('button',{name:'Agenda view',exact:true}).click();
        assert.equal(await page.locator('.timetable_agenda_item:visible').count(),initial.timetable.week.length);
        await page.locator('.student_subnav').getByRole('link',{name:'Overview',exact:true}).click();
        assert(await page.locator('#student_timetable_overview').isVisible());
        await page.getByRole('button',{name:'Timetable',exact:true}).click();
        const timetableBackground = await page.locator('.student_timetable_view').evaluate(el=>getComputedStyle(el).backgroundColor);
        await visit(page,'on-duty');
        assert.equal(await page.locator('.student_od_view').evaluate(el=>getComputedStyle(el).backgroundColor),timetableBackground);
        assert.equal(await page.locator('.student_main').evaluate(el=>getComputedStyle(el).backgroundColor),timetableBackground);
        await visit(page,'attendance');
        assert.equal(await page.locator('.attendance_kpi:visible').count(),4);
        assert.equal(await page.locator('.attendance_register_row').count(),initial.attendance.rows.length);
        assert.equal(await page.locator('.attendance_status.present').first().evaluate(element=>getComputedStyle(element).color),'rgb(14, 134, 100)');
        assert.equal(await page.locator('.attendance_tabs').count(),0);
        assert.equal(await page.locator('.student_subnav a').count(),6);
        assert.equal(await page.locator('.student_subnav').getByRole('link',{name:'Green Card',exact:true}).count(),1);
        await page.locator('.student_subnav').getByRole('link',{name:'Summary',exact:true}).click();
        assert(await page.locator('#student_attendance_summary').isVisible());
        await page.locator('.student_subnav').getByRole('link',{name:'Session register',exact:true}).click();
        assert.equal(await page.locator('.attendance_register_row:visible').count(),initial.attendance.rows.length);
        await page.locator('.student_subnav').getByRole('link',{name:'Hourly attendance',exact:true}).click();
        const hourly=page.locator('#student_attendance_hourly');
        await hourly.getByRole('heading',{name:'Hourly Attendance',exact:true}).waitFor();
        assert.equal(await hourly.locator('.attendance_hourly_row:visible').count(),initial.attendance.rows.length);
        assert.equal(await hourly.locator('[data-attendance-hourly-count=recorded]').innerText(),String(initial.attendance.rows.length));
        assert.equal(await hourly.getByLabel('Student',{exact:true}).getAttribute('readonly'),'readonly');
        assert.equal(await hourly.locator('h1').evaluate(el=>getComputedStyle(el).fontSize),'26px');
        assert.equal(await hourly.locator('h1').evaluate(el=>getComputedStyle(el).fontWeight),'780');
        assert.equal(await hourly.locator('.attendance_kpi strong').first().evaluate(el=>getComputedStyle(el).fontWeight),'650');
        const slotCounts=await hourly.locator('[data-attendance-hourly-slots] tr').evaluateAll(rows=>rows.map(row=>Number(row.cells[1]?.textContent || 0)));
        assert.equal(slotCounts.reduce((sum,value)=>sum+value,0),initial.attendance.rows.length);
        await hourly.getByLabel('Attendance status',{exact:true}).selectOption('absent');
        assert.equal(await hourly.locator('.attendance_hourly_row:visible').count(),initial.attendance.rows.filter(row=>row.status==='absent').length);
        await hourly.getByRole('button',{name:'Reset',exact:true}).click();
        await hourly.getByRole('searchbox',{name:'Search hourly attendance',exact:true}).fill('NO MATCH HOURLY QA');
        assert.equal(await hourly.locator('[data-attendance-hourly-count=recorded]').innerText(),'0');
        assert(await hourly.locator('.attendance_hourly_no_matches').isVisible());
        await hourly.getByRole('button',{name:'Reset',exact:true}).click();
        assert.equal(await hourly.locator('.attendance_hourly_row:visible').count(),initial.attendance.rows.length);
        for(const width of [320,390,768,1440]) {
            await page.setViewportSize({width,height:1000});
            assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),`Hourly attendance overflows at ${width}`);
        }
        await assertCampusTheme(page);
        await page.screenshot({path:path.join(out,'student-hourly-attendance-1440.png'),fullPage:true});
        await page.locator('.student_subnav').getByRole('link',{name:'Attendance calendar',exact:true}).click();
        assert(await page.locator('.attendance_month_grid .attendance_day').count() >= 35);
        await page.setViewportSize({width:390,height:844});
        assert.equal(await page.locator('.attendance_month_grid').evaluate(el=>getComputedStyle(el).gridTemplateColumns.split(' ').length),7);
        assert(await page.locator('.attendance_calendar_scroll:visible').evaluate(el=>el.scrollWidth>el.clientWidth));
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
        await page.setViewportSize({width:1440,height:1000});
        await page.setViewportSize({width:390,height:844});
        assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),'Attendance page overflows phone viewport');
        await page.setViewportSize({width:1440,height:1000});
        await visit(page,'profile');
        assert.equal(await page.locator('.profile_metric').count(),3);
        assert.deepEqual(await page.locator('.profile_metric strong').first().evaluate(el=>({
            size:getComputedStyle(el).fontSize, weight:getComputedStyle(el).fontWeight,
        })),{size:'17px',weight:'600'});
        assert.match(await page.locator('.profile_completeness').innerText(),new RegExp(`${initial.profile.percent}%`));
        assert.equal(await page.locator('.profile_status.good').first().evaluate(element=>getComputedStyle(element).color),'rgb(22, 131, 93)');
        await page.locator('.student_subnav').getByRole('link',{name:'Documents',exact:true}).click();
        assert(await page.locator('#student_documents').isVisible());
        await page.locator('.student_subnav').getByRole('link',{name:'My Profile',exact:true}).click();
        assert(await page.locator('#student_profile_overview').isVisible());
        await page.locator('.student_subnav').getByRole('link',{name:'Documents',exact:true}).click();
        assert(await page.locator('#student_documents').evaluate(element=>element.getBoundingClientRect().top>=128),'Sticky header obscures the document anchor');
        await page.locator('.student_subnav').getByRole('link',{name:'Personal details',exact:true}).click();
        await page.locator('.profile_contact_edit summary').click();
        await page.locator('#profile_phone').fill('invalid');
        await page.locator('#profile_city').fill('Coimbatore');
        await page.getByRole('button',{name:'Save contact details'}).click();
        await page.getByText('Enter a valid contact phone number.',{exact:true}).waitFor();
        assert.equal(new URL(page.url()).hash,'#student_personal');
        assert(await page.locator('#profile_phone').isVisible());
        assert.equal(await page.locator('#profile_phone').inputValue(),'invalid');
        assert.equal(await page.locator('#profile_city').inputValue(),'Coimbatore');
        await page.locator('#profile_phone').fill('+91 90000 00123');
        await page.locator('#profile_city').fill('Coimbatore');
        await save(page,page.getByRole('button',{name:'Save contact details'}));
        assert.equal(new URL(page.url()).hash,'#student_personal');
        await page.reload({waitUntil:'load'});
        // Read only after the reloaded profile form is rendered; a stale/partial page made this check flaky.
        await page.locator('#student_main h1:visible').waitFor();
        await page.locator('.student_subnav').getByRole('link',{name:'Personal details',exact:true}).click();
        if(!await page.locator('#profile_phone').isVisible()) await page.locator('.profile_contact_edit summary').click();
        await page.waitForFunction(()=>document.querySelector('#profile_city')?.value==='Coimbatore',null,{timeout:15000})
            .catch(()=>{});
        assert.equal(await page.locator('#profile_city').inputValue(),'Coimbatore');
        assert.equal((await snapshot(page)).student.phone,'+91 90000 00123');
        await assert.rejects(()=>rpc(page,'campus.student.portal','act',['profile',{first_name:'Forged'}]));
        await assert.rejects(()=>rpc(page,'op.student','write',[[initial.student_id],{first_name:'Forged'}]));
        await assert.rejects(()=>rpc(page,'campus.dashboard','get_owner_metrics'));
        await assertCampusTheme(page);
        await page.screenshot({path:path.join(out,'student-profile-1440.png'),fullPage:true});
        await visit(page,'notices');
        assert(await page.locator('#student_main h1:visible').evaluate(element=>element.getBoundingClientRect().top>=120),'Navigation did not reset the native portal scroll container');
        await page.locator('.student_subnav').getByRole('link',{name:'Notices & Circulars',exact:true}).click();
        assert.equal(await page.locator('[data-notice-record] .badge.urgent').first().evaluate(element=>getComputedStyle(element).color),'rgb(180, 71, 58)');
        const noticeTypography=await page.locator('[data-notice-record] .notice-body span').first().evaluate(element=>({color:getComputedStyle(element).color,size:getComputedStyle(element).fontSize,font:getComputedStyle(element).fontFamily}));
        // Saved notice rich text uses the shared body size and SOP palette.
        assert.equal(noticeTypography.color,'rgb(85, 107, 130)'); assert.equal(noticeTypography.size,'14px'); assert.match(noticeTypography.font,/^Inter,/);
        await page.locator('[data-notices-filter="search"]').fill('no-such-published-notice');
        await page.locator('[data-notices-apply="notices"]').click();
        assert.equal(await page.locator('[data-notice-record]:visible').count(),0);
        await page.locator('[data-notices-reset="notices"]').click();
        await save(page,page.getByRole('button',{name:'Mark read',exact:true}).first());
        assert.equal((await snapshot(page)).unread,initial.unread-1);
        assert.equal(new URL(page.url()).hash,'#student_notice_list');
        await page.locator('.student_subnav').getByRole('link',{name:'College Events',exact:true}).click();
        assert.equal(await page.locator('[data-event-record]:visible').count(),1);
        assert.equal(await page.locator('[data-event-record] h3').first().evaluate(element=>getComputedStyle(element).color),'rgb(19, 42, 68)');
        assert(!await page.locator('#student_main').textContent().then(text=>text.includes('PRIVATE DRAFT EVENT QA')));
        const [calendarDownload]=await Promise.all([page.waitForEvent('download'),page.locator('[data-event-ics]').first().click()]);
        const calendarText=await fs.readFile(await calendarDownload.path(),'utf8');
        assert.match(calendarText,/BEGIN:VCALENDAR/); assert.match(calendarText,/DTSTART:\d{8}T\d{6}Z/);
        await page.locator('.student_subnav').getByRole('link',{name:'Academic Calendar',exact:true}).click();
        const originalMonth=await page.locator('[data-notices-month-title]').innerText();
        await page.locator('[data-notices-month="next"]').click();
        assert.notEqual(await page.locator('[data-notices-month-title]').innerText(),originalMonth);
        await page.locator('[data-notices-month="prev"]').click();
        assert.equal(await page.locator('[data-notices-month-title]').innerText(),originalMonth);
        assert(await page.locator('.cal-event').count()>0);
        await page.setViewportSize({width:390,height:844});
        assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),'Calendar overflows phone viewport');
        await page.setViewportSize({width:1440,height:1000});
        await visit(page,'requests');
        await page.getByRole('heading',{name:'Student Services',exact:true,level:1}).waitFor();
        assert.equal(await page.locator('.requests_view').getByRole('link',{name:'Help & Feedback',exact:true}).getAttribute('href'),'/my/campus/student/help');
        await page.locator('.student_subnav').getByRole('link',{name:'New request',exact:true}).click();
        const kind=initial.request_types.find(item=>item.code==='bonafide') || initial.request_types[0];
        await page.locator('#student_request_type').selectOption(String(kind.id));
        await page.locator('#student_request_title').fill('Bonafide for scholarship verification');
        await page.locator('#student_request_description').fill('Please issue an official bonafide certificate for the scholarship office.');
        await page.locator('#student_request_office').selectOption('academic');
        await page.locator('#student_request_priority').selectOption('deadline');
        await page.locator('#student_request_accuracy').check();
        await page.locator('#student_request_file').setInputFiles({name:'fake.pdf',mimeType:'application/pdf',buffer:Buffer.from('Not a PDF')});
        await page.getByRole('button',{name:'Submit request',exact:true}).click();
        await page.getByText('Only PDF, PNG, JPEG or UTF-8 text with matching content is permitted.',{exact:true}).waitFor();
        assert.equal(await page.locator('#student_request_title').inputValue(),'Bonafide for scholarship verification');
        assert.equal(await page.locator('#student_request_file').evaluate(input=>input.files[0]?.name),'fake.pdf');
        assert.equal(await page.locator('#student_request_office').inputValue(),'academic');
        assert.equal(await page.locator('#student_request_priority').inputValue(),'deadline');
        assert(await page.locator('#student_request_accuracy').isChecked());
        await page.locator('#student_request_file').setInputFiles({name:'support.txt',mimeType:'text/plain',buffer:Buffer.from('Synthetic student supporting document.')});
        await save(page,page.getByRole('button',{name:'Submit request',exact:true}));
        let data=await snapshot(page);
        assert.equal(data.requests.length,1);
        const record=data.requests[0];
        assert.equal(new URL(page.url()).hash,'#student_request_history');
        assert.equal(data.request_ui.rows[0].office,'Academic office');
        assert.equal(data.request_ui.rows[0].priority,'Deadline approaching');
        assert.equal(await page.locator('[data-request-row] .status').first().evaluate(element=>getComputedStyle(element).color),'rgb(85, 107, 130)');
        await page.locator('[data-request-filter="search"]').fill('no-such-student-request');
        assert.equal(await page.locator('[data-request-row]:visible').count(),0);
        await page.locator('[data-request-reset]').click();
        await page.locator(`[data-request-row] a[href="#student_request_detail_${record.id}"]`).click();
        const retry={type_id:kind.id,key:data.submission_key,title:'Retry request',description:'Retry after a network interruption.'};
        const duplicate=await Promise.all([rpc(page,'campus.student.portal','act',['request',retry]),rpc(page,'campus.student.portal','act',['request',retry])]);
        assert(duplicate.every(item=>item.reference===record.reference));
        assert.equal((await snapshot(page)).requests.length,1);
        const staff=await browser.newPage();
        await login(staff,'owner.ui.qa');
        await staff.goto(base+'/web');
        await rpc(staff,'campus.service.request','write',[[record.id],{portal_reply:'Confirm the institution receiving the certificate.'}]);
        await rpc(staff,'campus.service.request','action_portal_information',[[record.id]]);
        await page.reload();
        await page.locator(`[data-request-dialog="${record.id}"][open]`).waitFor();
        await page.locator('textarea[name=reply]').fill('Scholarship office, QA Demo College');
        await save(page,page.getByRole('button',{name:'Send information',exact:true}));
        assert.equal((await snapshot(page)).requests.find(item=>item.id===record.id).state,'submitted');
        await rpc(staff,'campus.service.request','action_approve',[[record.id]]);
        await rpc(staff,'campus.service.request','write',[[record.id],{portal_reply:'Your bonafide certificate is ready.',portal_result_file:Buffer.from('Official synthetic certificate for QA Arun.').toString('base64'),portal_result_filename:'bonafide.txt'}]);
        await rpc(staff,'campus.service.request','action_portal_ready',[[record.id]]);
        await page.reload();
        await page.locator(`[data-request-dialog="${record.id}"][open]`).waitFor();
        const final=await page.request.get(base+`/my/campus/student/download/request/${record.id}`);
        assert.equal(final.status(),200); assert.match(await final.text(),/QA Arun/);
        const support=initial.request_types.find(item=>item.code==='support');
        const attempt={type_id:support.id,key:(await snapshot(page)).submission_key,title:'Student support QA',description:'Concurrent first submission from two tabs.'};
        const simultaneous=await Promise.all([
            rpc(page,'campus.student.portal','act',['request',attempt]),
            rpc(page,'campus.student.portal','act',['request',{...attempt,key:require('node:crypto').randomUUID().replaceAll('-','')}])
        ]);
        assert.equal(simultaneous[0].reference,simultaneous[1].reference);
        assert.equal((await snapshot(page)).requests.filter(item=>item.type_id===support.id).length,1);
        await assertCampusTheme(page);
        await page.screenshot({path:path.join(out,'student-requests-1440.png'),fullPage:true});
        await page.getByRole('button',{name:'Close request details',exact:true}).click();
        for (const width of [320,390,768,1440]) {
            await page.setViewportSize({width,height:900});
            for (const label of ['Overview','New request','My requests','Certificates & documents']) {
                await page.locator('.student_subnav').getByRole('link',{name:label,exact:true}).click();
                assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`Requests overflow at ${width}: ${label}`);
            }
        }
        await visit(page,'library');
        await page.locator('[data-library-page="overview"]').waitFor({state:'visible'});
        await page.getByRole('searchbox',{name:'Search the catalogue',exact:true}).fill('STUDENT-LIB-2');
        await page.getByRole('button',{name:'Search catalogue →',exact:true}).click();
        assert.equal(await page.locator('[data-library-book]:visible').count(),1);
        await page.locator('[data-library-reset]').click();
        const library=(await snapshot(page)).library_ui;
        const libraryLoan=library.current.find(row=>row.code==='STUDENT-LIB-1');
        assert(libraryLoan.overdue);
        await page.locator('.student_subnav').getByRole('link',{name:'My loans',exact:true}).click();
        assert.equal(await page.locator('#student_library_loans .status.overdue').first().evaluate(element=>getComputedStyle(element).color),'rgb(180, 71, 58)');
        await page.getByRole('button',{name:'Request renewal',exact:true}).click();
        assert.equal(await page.locator('#library_request_loan').inputValue(),String(libraryLoan.id));
        await page.locator('#library_request_note').fill('Synthetic renewal enquiry for library staff review.');
        await save(page,page.getByRole('button',{name:'Submit library enquiry',exact:true}));
        const afterLibrary=(await snapshot(page)).library_ui;
        assert(afterLibrary.active_enquiry);
        assert.equal(afterLibrary.current.find(row=>row.id===libraryLoan.id).due,libraryLoan.due);
        await save(page,page.getByRole('button',{name:'Cancel enquiry',exact:true}));
        assert.equal((await snapshot(page)).library_ui.active_enquiry,null);
        for(const width of [320,390,768,1440]) {
            await page.setViewportSize({width,height:900});
            for(const label of ['Overview','Catalogue','My loans','Reservations & requests','Digital resources']) {
                await page.locator('.student_subnav').getByRole('link',{name:label,exact:true}).click();
                assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`Library overflow at ${width}: ${label}`);
            }
        }
        await page.locator('.student_subnav').getByRole('link',{name:'Overview',exact:true}).click();
        await assertCampusTheme(page);
        await page.screenshot({path:path.join(out,'student-library-1440.png'),fullPage:true});
        await visit(page,'help');
        assert.match(await page.locator('.help_view h1').evaluate(element=>getComputedStyle(element).fontFamily),/Inter/);
        assert.equal(await page.locator('.help_view h1').evaluate(element=>getComputedStyle(element).fontSize),'26px');
        await page.locator('.help_view .faq summary').first().click();
        assert(await page.locator('.help_view .faq .answer').first().isVisible());
        for(const width of [320,390,768,1440]) {
            await page.setViewportSize({width,height:900});
            assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`Help form overflow at ${width}`);
        }
        await page.locator('#student_feedback_category').selectOption('services');
        await page.locator('#student_feedback_score').selectOption('4');
        await page.locator('#student_feedback_comments').fill('Please extend the student services help desk hours.');
        await save(page,page.getByRole('button',{name:'Submit feedback',exact:true}));
        assert.equal((await snapshot(page)).help_ui.feedback.category,'Student services');
        await page.reload();
        await page.locator('.feedback-receipt').waitFor();
        assert.equal(await page.locator('.feedback-receipt .saved-comments').evaluate(element=>getComputedStyle(element).color),'rgb(14, 134, 100)');
        assert.equal(await page.locator('#student_help_feedback_form').count(),0);
        await assertCampusTheme(page);
        await page.screenshot({path:path.join(out,'student-help-feedback-1440.png'),fullPage:true});
        await visit(page,'fees');
        assert(await page.locator('#student_yearly_payments').isVisible());
        assert.match(await page.locator('#student_yearly_payments').innerText(),/₹/);
        const receipts=(await snapshot(page)).fees.payments;
        assert.equal(receipts.length,2);
        await page.locator('.student_subnav').getByRole('link',{name:'Fee details',exact:true}).click();
        assert.equal(await page.locator('.fee_ledger_row:visible').count(),initial.fees.invoices.length);
        await page.locator('[data-fee-filter="status"]').selectOption('Paid');
        await page.locator('[data-fee-apply="details"]').click();
        assert.equal(await page.locator('.fee_ledger_row:visible').count(),0);
        assert(await page.locator('[data-fee-empty="details"]').isVisible());
        await page.locator('[data-fee-reset="details"]').click();
        await page.locator('.student_subnav').getByRole('link',{name:'Payment history & receipts',exact:true}).click();
        assert.equal(await page.locator('.fee_receipt_row:visible').count(),receipts.length);
        assert.equal(await page.locator('.fee_receipt_row .badge.done').first().evaluate(element=>getComputedStyle(element).color),'rgb(14, 134, 100)');
        await page.locator('[data-fee-filter="search"]').fill('no-such-receipt');
        await page.locator('[data-fee-apply="history"]').click();
        assert.equal(await page.locator('.fee_receipt_row:visible').count(),0);
        await page.locator('[data-fee-reset="history"]').click();
        assert.equal(await page.locator('.fee_receipt_row:visible').count(),receipts.length);
        await page.locator('.student_subnav').getByRole('link',{name:'Scholarships & concessions',exact:true}).click();
        assert(await page.locator('#student_fee_aid').isVisible());
        await page.locator('.student_subnav').getByRole('link',{name:'Overview',exact:true}).click();
        await page.setViewportSize({width:390,height:844});
        assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),'Fees page overflows phone viewport');
        await page.setViewportSize({width:1440,height:1000});
        const pdf=await page.request.get(base+receipts[0].url);
        assert.equal(pdf.status(),200); assert.equal((await pdf.body()).subarray(0,5).toString(),'%PDF-');
        await fs.writeFile(path.join(out,'student-receipt.pdf'),await pdf.body());
        await assertCampusTheme(page);
        await page.screenshot({path:path.join(out,'student-fees-1440.png'),fullPage:true});
        const other=await browser.newPage();
        await login(other,'student.other.qa');
        await other.goto(base+'/my/campus');
        const foreign=await snapshot(other);
        assert.notEqual(foreign.student_id,initial.student_id); assert.equal(foreign.fees.recorded,false);
        await assert.rejects(()=>rpc(page,'campus.student.portal','snapshot',[foreign.placement.id]));
        for(const url of [receipts[0].url,`/my/campus/student/download/request/${record.id}`]) {
            assert.equal((await other.request.get(base+url)).status(),404);
        }
        await assert.rejects(()=>rpc(other,'campus.student.portal','act',['cancel',{request_id:record.id}]));
        const noCsrf=await page.request.post(base+'/my/campus/student/action',{form:{operation:'profile',city:'Forged'}});
        assert.equal(noCsrf.status(),400);
        const oldUrl=page.url();
        await page.route('**/my/campus/student/attendance*',route=>route.abort());
        await page.locator('.student_sidebar a[href*="/student/attendance"]').click();
        await page.locator('.student_network_error:visible').waitFor();
        assert.equal(page.url(),oldUrl); assert(await page.locator('#student_fees_overview').isVisible());
        await page.unroute('**/my/campus/student/attendance*');
        await page.getByRole('button',{name:'Retry',exact:true}).click();
        await page.waitForURL(/\/student\/attendance/);
        await assertCampusTheme(page);
        await page.screenshot({path:path.join(out,'student-attendance-1440.png'),fullPage:true});
        for(const width of [768,390]) {
            await page.setViewportSize({width,height:900});
            await page.getByRole('button',{name:'Toggle student navigation'}).click();
            await page.keyboard.press('Escape');
            assert.equal(await page.getByRole('button',{name:'Toggle student navigation'}).getAttribute('aria-expanded'),'false');
            for(const route of ['dashboard','fees','requests']) {
                await page.goto(base+'/my/campus/student/'+route);
                assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),`Overflow on ${route} at ${width}`);
            }
            await page.goto(base+'/my/campus/student/dashboard');
            await assertCampusTheme(page);
            await page.screenshot({path:path.join(out,`student-dashboard-${width}.png`),fullPage:true});
            if(width===390) {
                await page.locator('.student_stats').first().evaluate(element=>element.scrollIntoView({block:'start'}));
                await assertCampusTheme(page);
                await page.screenshot({path:path.join(out,'student-summary-390.png')});
            }
        }
        await page.goto(base+'/web/session/logout?redirect=/web/login');
        await page.goBack();
        await page.waitForURL(/\/web\/login/);
        assert.equal(await page.locator('#student_main').count(),0);
        assert.deepEqual(errors,[]);
        await fs.writeFile(path.join(out,'verification.json'),JSON.stringify({source:process.env.GITHUB_SHA,run:process.env.GITHUB_RUN_ID,
            routes,accountPreferencesPersistence:true,accountPreferencesReset:true,profileReload:true,profileValidationRecovery:true,noticePersistence:true,requestConcurrentRetry:true,staffRequestWorkflow:true,
            receiptPdf:true,studentIDOR:true,csrf:true,networkRetry:true,logoutBack:true,responsive:[1440,768,390],
            ledger:{assessed:initial.fees.assessed,paid:initial.fees.paid,due:initial.fees.due},attendance:initial.attendance.rate,consoleErrors:errors},null,2));
        console.log('Student Portal: all scoped routes, saved workflows, PDF, IDOR, CSRF, retry, logout and responsive checks passed.');
    } catch(error) {
        await page.screenshot({path:path.join(out,'failure.png'),fullPage:true}).catch(()=>{});
        await fs.writeFile(path.join(out,'failure.html'),await page.evaluate(()=>{
            const body=document.body.cloneNode(true);
            body.querySelectorAll('script,input[name=csrf_token],input[type=password]').forEach(node=>node.remove());
            return body.outerHTML;
        })).catch(()=>{});
        await fs.writeFile(path.join(out,'failure.txt'),String(error.stack));
        throw error;
    } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
