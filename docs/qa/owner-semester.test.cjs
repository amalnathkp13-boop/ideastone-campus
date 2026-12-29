const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../../addons/ideastone_erp/static/src/js/dashboard.js'), 'utf8')
    .replace(/^import .*;$/gm, '').replace(/export class /g, 'class ');
const stub = class {};
const {CampusBase, OwnerReportFilters} = vm.runInNewContext(source + '\n({CampusBase, OwnerReportFilters})', {
    Component: stub, Dialog: stub, FacultyHome: stub, FacultyDepartments: stub, FacultyCommunication: stub,
    FacultyCampusServices: stub, OwnerSettings: stub, HodDashboard: stub,
    FormViewDialog: stub, registry: {category: () => ({add() {}})}, useState: state => state, useService: () => ({}),
});
const term = {id: 8, name: 'Odd semester', year_id: 4, start: '2026-07-01', end: '2026-12-27'};

function dashboard(ui) {
    return Object.assign(Object.create(CampusBase.prototype), {
        state: {today: '2026-12-27', ownerFilters: {date_from: '2026-12-01', date_to: '2026-12-27', year_id: ''},
            ownerAppliedFilters: {}, ownerMetrics: {overview_ui: ui}},
    });
}

test('Semester opens the picker when no unique current term is available', async () => {
    for (const ui of [{semester: null, semesters: []}, {semester: null, semesters: [term]}]) {
        const app = dashboard(ui);
        let opened = false;
        app.ownerOpenFilters = mode => { opened = mode; };
        app.loadOwnerMetrics = () => assert.fail('Do not apply an invented semester range');
        await app.ownerPeriod('semester');
        assert.equal(opened, true);
        assert.equal(app.state.ownerFilters.date_from, '2026-12-01');
    }
});

test('current semester reloads the report with recorded dates and persists the route', async () => {
    const app = dashboard({semester: term, semesters: [term]});
    app.state.ownerFeeYearId = 0;
    app.state.ownerChartMonths = 8;
    let requested, route;
    app.orm = {call: async (_model, _method, args) => {
        requested = {...args[0]};
        return {overview_ui: {semester: term, semesters: [term]}};
    }};
    app.router = {pushState: value => { route = value; }};
    await app.ownerPeriod('semester');
    assert.equal(requested.date_from, term.start);
    assert.equal(requested.date_to, term.end);
    assert.equal(route.owner_from, term.start);
    assert.equal(app.ownerPeriodSelected('semester'), true);
});

test('picker selection scopes dates and academic year; custom dates clear its selection', () => {
    const dialog = Object.create(OwnerReportFilters.prototype);
    dialog.props = {filters: {date_from: '', date_to: '', year_id: ''}, semesters: [term, {...term, id: 9, year_id: 5}]};
    dialog.setup();
    dialog.semesterChanged({target: {value: '8'}});
    assert.equal(dialog.state.date_from, term.start);
    assert.equal(dialog.state.date_to, term.end);
    assert.equal(dialog.state.year_id, 4);
    assert.equal(dialog.semesters.length, 1);
    assert.equal(dialog.semesterId, 8);
    dialog.state.date_from = '2026-08-01';
    assert.equal(dialog.semesterId, '');
    dialog.state.year_id = '99';
    assert.equal(dialog.semesters.length, 0);
});

test('historical semesters stay selected only within their academic scope', () => {
    const app = dashboard({semester: null, semesters: [term]});
    app.state.ownerAppliedFilters = {date_from: term.start, date_to: term.end, year_id: '4'};
    assert.equal(app.ownerPeriodSelected('semester'), true);
    app.state.ownerAppliedFilters.year_id = '5';
    assert.equal(app.ownerPeriodSelected('semester'), false);
});

test('reopening filters normalizes the academic year restored from the URL', () => {
    const dialog = Object.create(OwnerReportFilters.prototype);
    dialog.props = {filters: {date_from: term.start, date_to: term.end, year_id: '4'}, semesters: [term]};
    dialog.setup();
    assert.equal(dialog.state.year_id, 4);
    assert.equal(dialog.semesterId, term.id);
});

function yearDialog(canCreate = true) {
    const dialog = Object.create(OwnerReportFilters.prototype);
    dialog.props = {filters: {date_from: '2026-12-01', date_to: '2026-12-27', year_id: ''}, years: [],
        yearSetup: {can_create: canCreate, company_id: 2, form_view_id: 40}, updateYears: () => {}};
    dialog.setup();
    return dialog;
}

test('saving an academic year refreshes only the active college and selects it without applying dates', async () => {
    const dialog = yearDialog();
    let form, options, updated;
    dialog.dialog = {add: (_type, props, config) => { form = props; options = config; }};
    dialog.props.updateYears = years => { updated = years; };
    dialog.orm = {searchRead: async (model, domain, fields, config) => {
        assert.equal(model, 'op.academic.year');
        assert.equal(JSON.stringify(domain), JSON.stringify([['company_id', '=', 2]]));
        assert.equal(config.context.active_test, false);
        assert.equal(JSON.stringify(config.context.allowed_company_ids), '[2]');
        return [{id: 42, name: '2026–27', active: true}];
    }};
    dialog.createYear();
    assert.equal(dialog.state.busy, true);
    assert.equal(form.context.default_company_id, 2);
    assert.equal(form.viewId, 40);
    await form.onRecordSaved({resId: 42});
    options.onClose();
    assert.equal(dialog.state.busy, false);
    assert.equal(dialog.state.year_id, 42);
    assert.equal(updated[0].name, '2026–27');
    assert.equal(dialog.state.date_from, '2026-12-01');
    assert.equal(dialog.state.date_to, '2026-12-27');
});

test('cancelling academic-year creation keeps the original selection and dates', () => {
    const dialog = yearDialog();
    let options;
    dialog.dialog = {add: (_type, _props, config) => { options = config; }};
    dialog.orm = {searchRead: () => assert.fail('Cancel must not reload or create records')};
    dialog.createYear();
    options.onClose();
    assert.equal(dialog.state.year_id, '');
    assert.equal(dialog.state.date_from, '2026-12-01');
    assert.equal(dialog.state.busy, false);
});

test('users without create access cannot open academic-year creation', () => {
    const dialog = yearDialog(false);
    dialog.dialog = {add: () => assert.fail('Read-only users cannot create academic years')};
    dialog.createYear();
    assert.equal(dialog.state.busy, false);
});

test('a refresh failure after saving preserves filters and gives a recovery message', async () => {
    const dialog = yearDialog();
    let form, options;
    dialog.dialog = {add: (_type, props, config) => { form = props; options = config; }};
    dialog.orm = {searchRead: async () => { throw Error('Connection lost'); }};
    dialog.createYear();
    await form.onRecordSaved({resId: 42});
    options.onClose();
    assert.equal(dialog.state.year_id, '');
    assert.equal(dialog.state.years.length, 0);
    assert.match(dialog.state.error, /saved.*could not be refreshed/);
    assert.equal(dialog.state.busy, false);
});

test('report filters remain usable when an older server omits year setup metadata', () => {
    const app = dashboard({});
    app.state.company = 'Current college';
    app.ownerCanOpen = () => false;
    let props;
    app.dialog = {add: (_type, value) => { props = value; }};
    app.ownerOpenFilters();
    assert.equal(props.yearSetup.company, 'Current college');
    assert.equal(props.yearSetup.can_create, false);
});
