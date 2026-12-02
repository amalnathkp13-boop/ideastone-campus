/** @odoo-module **/

import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { FormController } from "@web/views/form/form_controller";
import { formView } from "@web/views/form/form_view";

const EDITABLE_INPUT = "input:not([type=hidden],[readonly],[disabled]), textarea:not([readonly],[disabled]), select:not([disabled])";

class ProcurementRequestFormController extends FormController {
    async beforeExecuteActionButton(clickParams) {
        const record = this.model.root;
        if (clickParams.name === "action_submit" && record.data.faculty_view) {
            const valid = await record.checkValidity({ displayNotification: true });
            const hasProduct = record.data.line_ids.records.some((line) => line.data.product_id);
            if (!hasProduct) {
                await record.setInvalidField("line_ids");
                if (valid) {
                    this.model.notification.add(_t("Add at least one requested product."), { type: "danger" });
                }
            }
            if (!valid || !hasProduct) {
                const firstInvalid = Object.keys(record.activeFields).find((name) => record.isFieldInvalid(name));
                this.focusInvalidField(firstInvalid);
                return false;
            }
        }
        return super.beforeExecuteActionButton(clickParams);
    }

    focusInvalidField(name) {
        if (name === "line_ids" || name === "justification") {
            const tab = this.rootRef.el?.querySelector('[role="tab"][name="requested_products"]:not(.active)');
            tab?.click();
        }
        // Let the notebook and field error markers render before moving focus.
        browser.requestAnimationFrame(() => browser.requestAnimationFrame(() => {
            const field = this.rootRef.el?.querySelector(`.o_field_widget[name="${name}"]`);
            const invalidCell = field?.querySelector(".o_invalid_cell");
            const control = (invalidCell || field)?.querySelector(EDITABLE_INPUT)
                || field?.querySelector(".o_field_x2many_list_row_add a");
            control?.scrollIntoView({ block: "center", inline: "nearest" });
            control?.focus({ preventScroll: true });
        }));
    }
}

registry.category("views").add("campus_procurement_request_form", {
    ...formView,
    Controller: ProcurementRequestFormController,
});
