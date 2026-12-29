// Exercise the real Odoo UI against a disposable, loopback-only CI database.
const {chromium} = require('playwright');
const {assertCampusTheme} = require('../campus-theme.cjs');
const fs = require('node:fs/promises');
const path = require('node:path');
const base = 'http://127.0.0.1:18069';
const out = process.env.FACULTY_QA_OUT;
if (!out || !process.env.FACULTY_QA_PASSWORD) throw Error('Disposable QA configuration required');
async function assertSopTheme(heading, titleColor = 'rgb(19, 42, 68)') {
    const actual = await heading.evaluate(el => {
        const style = getComputedStyle(el);
        return [style.fontFamily.split(',')[0], style.fontSize, style.fontWeight, style.color];
    });
    const expected = ['Inter', '27px', '650', titleColor];
    if (actual.some((value, i) => value !== expected[i])) throw Error(`Faculty task-list title theme drifted: ${actual}`);
}
async function diagnosticMarkup(page) {
    return page.evaluate(() => {
        const body = document.body.cloneNode(true);
        body.querySelectorAll('script, input[name=csrf_token], input[type=password]').forEach(node => node.remove());
        return body.outerHTML;
    });
}
(async () => {
    await fs.mkdir(out, {recursive:true});
    const browser = await chromium.launch({headless:true});
    let page;
    try {
        page = await browser.newPage({viewport:{width:1440,height:1000},reducedMotion:'reduce'});
        page.setDefaultTimeout(90000);
        const errors=[];
        page.on('pageerror', error => errors.push(error.message));
        await page.goto(base+'/web/login?db=ci');
        await page.locator('input[name=login]').fill('faculty.ui.qa');
        await page.locator('input[name=password]').fill(process.env.FACULTY_QA_PASSWORD);
        // Wait for the login POST to finish before navigating elsewhere; navigating early cancels it.
        await Promise.all([page.waitForURL(url=>!url.pathname.startsWith('/web/login')), page.locator('button[type=submit]').click()]);
        await page.goto(base+'/web#action=ideastone_erp.action_dashboard');
        await page.locator('body.campus_faculty_workspace').waitFor();
        await page.getByRole('heading', {name:'Welcome back, QA Faculty'}).waitFor();
        await assertCampusTheme(page);
        await page.screenshot({path:path.join(out,'faculty-overview-1440.png')});
        await page.locator('.campus_sidebar').getByRole('button',{name:'My task list',exact:true}).click();
        const taskNav = page.locator('.campus_faculty_subnav');
        const teachingTitle = page.getByRole('heading',{name:'My Teaching Subjects',exact:true,level:1});
        await teachingTitle.waitFor();
        const tabs = ['Overview','My Teaching Subjects','Timetable','Student Attendance','My Mentorship Class','My Tasks & e-Diary',
            'Examinations & Marks','Assignments','Alternate Hour','Lesson Plans','Circulars & Announcements'];
        for (const label of tabs) await taskNav.getByRole('button',{name:label,exact:true}).waitFor();
        // Count only the task tabs: the bar also holds scroll buttons and, with navigation customization, a customize button.
        if (await taskNav.locator('button:not(.campus_subnav_scroll):not(.campus_customize_navigation)').count() !== tabs.length) throw Error('Unexpected My Task List tabs');
        if(await page.locator('.campus_sidebar').getByRole('button',{name:'Subject-wise Attendance',exact:true}).count()) throw Error('Faculty attendance must stay under My Task List');
        await assertSopTheme(teachingTitle, 'rgb(23, 43, 64)');
        await page.screenshot({path:path.join(out,'faculty-module-1440.png')});
        await page.reload();
        await teachingTitle.waitFor();
        const diaryTitle = page.getByRole('heading',{name:'My Tasks & e-Diary',exact:true,level:1});
        await taskNav.getByRole('button',{name:'My Tasks & e-Diary',exact:true}).click();
        const createButton = page.getByRole('button',{name:'New Task',exact:true});
        await createButton.waitFor();
        const createBox=await createButton.boundingBox();
        const navigationBox=await page.locator('.campus_faculty_subnav').boundingBox();
        if(createBox.y < navigationBox.y + navigationBox.height) throw Error('Faculty topbar obscures native controls');
        await createButton.click();
        await page.getByLabel('Task Title',{exact:true}).fill('QA browser persisted task');
        const saveResponse = page.waitForResponse(response => response.url().includes('/campus.faculty.task.list/save_sop_task'));
        await page.getByRole('button',{name:'Add Task',exact:true}).click();
        const saveData = await (await saveResponse).json();
        if (saveData.error) throw Error(JSON.stringify(saveData.error));
        const saved = await page.evaluate(async () => {
            const response=await fetch('/web/dataset/call_kw/campus.faculty.task/search_read',{
                method:'POST',headers:{'Content-Type':'application/json'},
                body:JSON.stringify({jsonrpc:'2.0',method:'call',params:{model:'campus.faculty.task',method:'search_read',
                    args:[[ ['name','=','QA browser persisted task'] ]],kwargs:{fields:['name','state']}}})});
            return response.json();
        });
        if (saved.result?.length !== 1) throw Error('Task was not persisted by the real form');
        await page.getByLabel('Teaching / Activity Notes',{exact:true}).fill('QA browser persisted diary');
        await page.getByRole('button',{name:'Save Diary Entry',exact:true}).click();
        await page.getByText('QA browser persisted diary',{exact:true}).waitFor();
        await assertSopTheme(diaryTitle);
        await page.screenshot({path:path.join(out,'faculty-diary-1440.png')});
        const assessment = await page.evaluate(async () => {
            const response=await fetch('/web/dataset/call_kw/campus.faculty.assessment/search_read',{
                method:'POST',headers:{'Content-Type':'application/json'},
                body:JSON.stringify({jsonrpc:'2.0',method:'call',params:{model:'campus.faculty.assessment',method:'search_read',
                    args:[[ ['name','=','QA Internal Assessment'] ]],kwargs:{fields:['total']}}})});
            return (await response.json()).result?.[0];
        });
        if (!assessment || assessment.total !== 21) throw Error('Synthetic weighted assessment is incorrect');
        const pdf=await page.request.get(base+'/report/pdf/ideastone_erp.faculty_assessment_document/'+assessment.id);
        const pdfBytes=await pdf.body();
        if(!pdf.ok() || pdfBytes.subarray(0,5).toString() !== '%PDF-') throw Error('Internal assessment PDF export failed');
        await fs.writeFile(path.join(out,'faculty-assessment.pdf'),pdfBytes);
        await page.goto(base+'/web#action=ideastone_erp.action_faculty_assessment');
        await page.locator('.o_data_row:visible').filter({hasText:'QA Internal Assessment'}).click();
        await page.getByRole('button',{name:'Reopen calculation',exact:true}).click();
        await page.locator('.o_field_widget[name=output_maximum] input').fill('30');
        const markSave = page.waitForResponse(response => response.url().includes('/campus.faculty.assessment/web_save'));
        await page.locator('.o_form_button_save:visible').click();
        const markSaveData = await (await markSave).json();
        if (markSaveData.error || markSaveData.result?.[0]?.total !== 25.2) throw Error('Reopened calculation did not persist the expected mark');
        await page.getByRole('button',{name:'Complete calculation',exact:true}).click();
        await page.getByRole('button',{name:'Reopen calculation',exact:true}).waitFor();
        await assertCampusTheme(page);
        await page.screenshot({path:path.join(out,'faculty-assessment-1440.png')});
        await page.reload();
        await page.getByRole('button',{name:'Reopen calculation',exact:true}).waitFor();
        await page.locator('.campus_sidebar').getByRole('button',{name:'My profile & payroll',exact:true}).click();
        await page.locator('.campus_faculty_subnav').getByRole('button',{name:'My staff profile',exact:true}).click();
        await page.getByRole('heading',{name:'My staff profile',exact:true,level:1}).waitFor();
        const profileNav = page.locator('.campus_faculty_subnav');
        if (await profileNav.locator(':scope > div').getByRole('button').count() !== 8) {
            throw Error('Expected overview and seven profile submodules');
        }
        for (const name of ['Previous submodules', 'Next submodules', 'Customize top navigation']) {
            await profileNav.getByRole('button', {name, exact:true}).waitFor();
        }
        await page.locator('.campus_faculty_subnav').getByRole('button',{name:'Leave requests',exact:true}).click();
        await page.getByRole('heading',{name:'Online Leave Apply & Status',exact:true}).waitFor();
        if(!await page.locator('.campus_leave_page .leave_balance').innerText().then(text=>text.includes('5 days'))) throw Error('Expired leave allocation inflated available balance');
        const leaveDay=new Date(); leaveDay.setUTCDate(leaveDay.getUTCDate()+7);
        leaveDay.setUTCDate(leaveDay.getUTCDate()+(7-leaveDay.getUTCDay()+1)%7);
        await page.getByLabel('From Date',{exact:true}).fill(leaveDay.toISOString().slice(0,10));
        await page.getByLabel('Reason',{exact:true}).fill('QA browser leave request');
        await page.getByText('No scheduled teaching periods overlap these dates and sessions.').waitFor();
        await page.getByRole('button',{name:'Submit Request',exact:false}).click();
        await page.locator('.leave_history tr').filter({hasText:'QA browser leave request'}).waitFor();
        if(!await page.locator('.campus_leave_page .leave_balance').innerText().then(text=>text.includes('4 days'))) throw Error('Pending leave did not reserve balance');
        await page.reload();
        await page.locator('.leave_history tr').filter({hasText:'QA browser leave request'}).waitFor();
        await assertCampusTheme(page);
        await page.screenshot({path:path.join(out,'faculty-leave-1440.png')});
        await page.locator('.campus_faculty_subnav').getByRole('button',{name:'Faculty development and appraisal',exact:true}).click();
        await page.getByRole('heading',{name:'Faculty development and appraisal',exact:true,level:1}).waitFor();
        await page.getByRole('button',{name:'Add activity',exact:false}).click();
        await page.getByLabel('Activity title *',{exact:true}).fill('QA browser appraisal');
        await page.getByLabel('Category *',{exact:true}).selectOption('fdp');
        await page.getByLabel('Duration (hours)',{exact:true}).fill('3.5');
        await page.getByLabel('Description / appraisal relevance',{exact:true}).fill('Synthetic saved training activity');
        await page.getByRole('button',{name:'Save activity',exact:true}).click();
        await page.locator('#devTable tr').filter({hasText:'QA browser appraisal'}).waitFor();
        await page.reload();
        await page.locator('#tab-development .dev-category').filter({hasText:'Training programmes'}).click();
        await page.locator('#devTable tr').filter({hasText:'QA browser appraisal'}).waitFor();
        await page.getByLabel('Name of the student',{exact:true}).fill('QA browser supervision');
        await page.getByLabel('Remark',{exact:true}).fill('Synthetic supervision progress');
        await page.locator('#mphilForm button[type=submit]').click();
        await page.locator('#mphilTable tr').filter({hasText:'QA browser supervision'}).waitFor();
        await page.reload();
        await page.locator('#mphilTable tr').filter({hasText:'QA browser supervision'}).waitFor();
        for(const label of ['Staff qualifications and documents','Salary agreements','Monthly payroll','Payroll History']) {
            await page.locator('.campus_faculty_subnav').getByRole('button',{name:label,exact:true}).click();
            await page.getByRole('heading',{name:label,exact:true,level:1}).waitFor();
        }
        await page.locator('.campus_sidebar').getByRole('button',{name:'My profile & payroll',exact:true}).click();
        await page.locator('.campus_faculty_subnav').getByRole('button',{name:'My staff profile',exact:true}).click();
        await page.getByRole('heading',{name:'My staff profile',exact:true,level:1}).waitFor();
        await page.locator('.campus_sidebar').getByRole('button',{name:'My task list',exact:true}).click();
        await taskNav.getByRole('button',{name:'Examinations & Marks',exact:true}).waitFor();
        await taskNav.getByRole('button',{name:'My Tasks & e-Diary',exact:true}).click();
        await page.getByText('QA browser persisted diary',{exact:true}).waitFor();
        await page.reload();
        await page.locator('body.campus_faculty_workspace').waitFor();
        await taskNav.getByRole('button',{name:'My Tasks & e-Diary',exact:true}).waitFor();
        await page.setViewportSize({width:390,height:844});
        await page.locator('.campus_mobile_toggle').click();
        await page.locator('.campus_sidebar.is-open').waitFor();
        await page.keyboard.press('Escape');
        await page.locator('.campus_sidebar:not(.is-open)').waitFor({state:'attached'});
        await page.locator('.campus_sidebar').waitFor({state:'hidden'});
        await assertSopTheme(diaryTitle);
        await page.screenshot({path:path.join(out,'faculty-mobile-390.png')});
        await fs.writeFile(path.join(out,'mobile-dom.html'),await diagnosticMarkup(page));
        const unobscured=await page.evaluate(()=>Boolean(document.elementFromPoint(window.innerWidth/2,window.innerHeight/2)?.closest('.campus_faculty_sop')));
        if(!unobscured) throw Error('An unexpected overlay covers the faculty list');
        const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth);
        if(overflow) throw Error('Faculty document overflows mobile viewport');
        if(errors.length) throw Error(errors.join('\n'));
        await fs.writeFile(path.join(out,'verification.json'),JSON.stringify({passed:true,
            checks:['faculty-only shell','main module and topbar navigation','diary form persistence','weighted assessment PDF','reopen and complete assessment form','seven profile submodules and profile-first routing','current leave balance','leave form persistence and pending balance','inline appraisal form persistence','supervision form persistence','qualification, agreement and payroll page rendering','reload navigation','mobile drawer Escape','mobile overflow','browser console'],errors},null,2));
    } catch (error) {
        if (page) {
            await page.screenshot({path:path.join(out,'failure.png')}).catch(()=>{});
            await fs.writeFile(path.join(out,'failure-dom.html'),await diagnosticMarkup(page));
            await fs.writeFile(path.join(out,'failure.txt'),`${error.stack}\nURL: ${page.url()}\n${await page.locator('body').innerText().catch(()=>'')}`);
        }
        throw error;
    } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
