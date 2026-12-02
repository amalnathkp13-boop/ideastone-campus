/** @odoo-module **/

import { registry } from "@web/core/registry";
import { SelectionField, selectionField } from "@web/views/fields/selection/selection_field";

class ProcurementDecisionField extends SelectionField {
    get options() {
        const allowed = {
            approve: ["approve", "returned", "rejected"],
            select: ["select", "quotes_return", "rejected"],
            assign: ["assign"],
            revise: ["revise"],
        }[this.props.record.context.default_decision];
        return super.options.filter(([value]) => !allowed || allowed.includes(value));
    }
}

registry.category("fields").add("procurement_decision", {
    ...selectionField,
    component: ProcurementDecisionField,
});
