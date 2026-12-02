/** @odoo-module **/
import { Component, onWillStart, useEffect, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class ProcurementWorkspace extends Component {
    static template = "ideastone_procurement.Workspace";
    static props = ["*"];
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.view = this.props.action.params?.view || "overview";
        this.state = useState({ loading: true, error: "", data: null, comparison: null, search: "", status: "",
            department_id: "", date_from: "", date_to: "", busy: false });
        this.request = 0;
        this.comparisonPanel = useRef("comparisonPanel");
        useEffect(() => { if (this.state.comparison) this.comparisonPanel.el?.scrollIntoView({
            block: "start", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
        }); }, () => [this.state.comparison?.indent.id]);
        onWillStart(() => this.load());
    }
    get title() {
        if (this.state.data?.faculty && this.view !== "quotations") return "My purchase requests";
        return { overview: "Indent & Procurement", indents: "Requests & indents", approvals: "Approval queue",
        quotations: "Vendor quotations", comparison: "Vendor comparison", orders: "Purchase orders",
        vendors: "Vendor directory", reports: "Procurement reports" }[this.view]; }
    get subtitle() {
        if (this.state.data?.faculty && this.view !== "quotations") return "Submit a request and check its overall approval.";
        return { overview: "From department requirements to an approved purchase order.",
        indents: "Track faculty requests and the indents raised from them.",
        approvals: "Requests and indents waiting for your action.",
        quotations: this.state.data?.faculty
            ? "Add at least three Indian vendor offers before sending them to Management."
            : "Review the offers submitted by the assigned faculty member.",
        comparison: "Compare eligible offers. Management makes the final vendor decision.",
        orders: "Prepare and release orders with the selected vendor’s terms.",
        vendors: "Existing supplier records available to your college.",
        reports: "Department, laboratory and approval-stage reporting from saved records." }[this.view]; }
    get filters() { return Object.fromEntries(["search", "status", "department_id", "date_from", "date_to"]
        .map(key => [key, this.state[key]]).filter(([, value]) => value)); }
    get metrics() { const s = this.state.data.stats; return [
        { title: "Purchase requests", value: s.total.toLocaleString("en-IN"), detail: "Faculty requests across all stages", icon: "file-text-o", tone: "blue" },
        { title: "Pending approvals", value: s.pending.toLocaleString("en-IN"), detail: "Waiting for your decision", icon: "clock-o", tone: "amber" },
        { title: "Awaiting quotations", value: s.collecting.toLocaleString("en-IN"), detail: "Vendor offers in progress", icon: "files-o", tone: "teal" },
        { title: "Approved procurement value", value: this.money(s.approved_value), detail: "Approved vendor selections", icon: "check-circle-o", tone: "green" },
    ]; }
    money(value) { return new Intl.NumberFormat("en-IN", { style: "currency", currency: this.state.data?.currency || "INR",
        maximumFractionDigits: 2 }).format(Number(value || 0)); }
    date(value) { return value ? new Date(`${value.slice(0, 10)}T12:00:00`).toLocaleDateString("en-GB", {
        day: "2-digit", month: "short", year: "numeric" }) : "—"; }
    offerLabel(offer) { return [offer.brand, offer.product].filter(Boolean).join(" · "); }
    tone(stage) { return ["rejected", "cancelled"].includes(stage) ? "danger" :
        ["approved", "vendor_approved", "po_created", "indent_approved"].includes(stage) ? "success" :
        ["pending", "returned", "hod", "manager", "principal", "raise_indent", "management", "vendor_review"].includes(stage)
            ? "warning" : "info"; }
    width(value, max) { return `width: ${Math.max(0, Math.min(100, Number(value || 0) / (max || 1) * 100))}%`; }
    get maxDepartment() { return Math.max(1, ...this.state.data.departments.map(d => d.value)); }
    get maxStatus() { return Math.max(1, ...this.state.data.status_groups.map(d => d.count)); }
    async load() {
        const request = ++this.request;
        this.state.loading = true; this.state.error = "";
        try {
            const data = await this.orm.call("campus.procurement.workspace", "get_data", [this.view, this.filters]);
            if (request === this.request) { this.state.data = data; this.state.comparison = null; }
        } catch (error) {
            if (request === this.request) this.state.error = error.data?.message || "Procurement records could not be loaded. Please retry.";
        } finally { if (request === this.request) this.state.loading = false; }
    }
    async run(callback) {
        if (this.state.busy) return;
        this.state.busy = true;
        try { return await callback(); }
        catch (error) { this.notification.add(error.data?.message || "The action could not be completed.", { type: "danger" }); }
        finally { this.state.busy = false; }
    }
    open(id = false) { return this.run(async () => this.action.doAction(
        await this.orm.call("campus.procurement.workspace", "record_action", [id]), { onClose: () => this.load() })); }
    review(id) { return this.run(async () => this.action.doAction(
        await this.orm.call("campus.purchase.request", "action_review", [[id]]), { onClose: () => this.load() })); }
    compare(id) { return this.run(async () => { this.state.comparison = await this.orm.call(
        "campus.procurement.workspace", "comparison", [id]); }); }
    go(view) { return this.action.doAction(`ideastone_procurement.action_${view}`); }
    policy() { return this.action.doAction("ideastone_procurement.action_policy"); }
    register() { return this.action.doAction("ideastone_procurement.action_indent_register"); }
    exportCsv() { return this.run(async () => this.action.doAction(await this.orm.call(
        "campus.procurement.workspace", "export_csv", [this.filters]))); }
    printComparison() { return this.run(async () => this.action.doAction(await this.orm.call(
        "campus.purchase.request", "action_print_comparison", [[this.state.comparison.indent.id]]))); }
    quote(id) { return this.action.doAction({ type: "ir.actions.act_window", res_model: "campus.procurement.quotation",
        res_id: id, views: [[false, "form"]] }); }
    vendor(id) { return this.action.doAction({ type: "ir.actions.act_window", res_model: "res.partner", res_id: id,
        views: [[false, "form"]] }); }
}
registry.category("actions").add("ideastone_procurement.workspace", ProcurementWorkspace);
