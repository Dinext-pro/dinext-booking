frappe.ui.form.on("DN Booking Settings", {
    setup(frm) {
        frm.get_field("raven_bot").df.get_query = () => ({
            query: "dinext_booking.api.v1.choices.raven_bots", translate_values: false,
        });
        const grid = frm.get_field("role_actions").grid;
        // Frappe translates Role links only for readers of the Role DocType.
        if (!frappe.model.can_read("Role")) {
            grid.get_docfield("role").formatter = value => frappe.utils.escape_html(__(value ?? ""));
        }
        const operation = grid.get_docfield("operation");
        operation.context = "Dinext Booking";
        operation.formatter = (value) => frappe.utils.escape_html(__(value ?? "", null, operation.context));
    },
    refresh(frm) {
        if (!frm.doc.enabled || !frm.perm[0].write) return;
        frm.add_custom_button(__("Set up a location"), async () => {
            const {message: defaults} = await frappe.call({
                method: "dinext_booking.install.location_defaults", type: "GET",
            });
            const dialog = new frappe.ui.Dialog({
                title: __("Set up a location"),
                no_focus: true,
                fields: [
                    {fieldname: "company", label: __("Company", null, "Dinext Booking"),
                        fieldtype: "Link", options: "Company", reqd: 1,
                        default: frappe.defaults.get_user_default("Company"),
                        description: defaults.can_select_company ? "" : __("Ask the system administrator for permission to select ERPNext companies.")},
                    {fieldname: "location", label: __("Location", null, "Dinext Booking"),
                        fieldtype: "Link", options: "Location", reqd: 1,
                        description: defaults.can_select_location ? "" : __("Ask the system administrator for permission to select ERPNext locations.")},
                    {fieldname: "location_type", label: __("Location Type"),
                        fieldtype: "Link", options: "DN Booking Location Type",
                        default: defaults.location_type, get_query: () => ({filters: {enabled: 1}})},
                    {fieldtype: "Section Break", label: __("First resource")},
                    {fieldname: "resource_type", label: __("Resource Type", null, "Dinext Booking"),
                        fieldtype: "Link", options: "DN Resource Type", reqd: 1,
                        default: defaults.resource_type, get_query: () => ({filters: {enabled: 1}})},
                    {fieldname: "resource_code", label: __("Resource Code"), fieldtype: "Data", reqd: 1},
                    {fieldname: "display_name", label: __("Display Name"), fieldtype: "Data",
                        description: __("Leave blank to use the resource code.")},
                    {fieldname: "allow_booking_users", fieldtype: "Check", default: 0,
                        label: __("Allow the Booking User role to view and book resources at this location only")},
                ],
                primary_action_label: __("Create and open resource"),
                async primary_action(values) {
                    const {message: resource} = await frappe.call({
                        method: "dinext_booking.install.setup_location", args: values, type: "POST", freeze: true,
                    });
                    dialog.hide();
                    frappe.set_route("Form", "DN Resource", resource);
                },
            });
            dialog.show();
        });
        frm.add_custom_button(__("Import office template"), () => {
            frappe.prompt([{fieldname: "location", label: __("Location", null, "Dinext Booking"),
                fieldtype: "Link", options: "DN Booking Location", reqd: 1}], ({location}) => {
                frappe.call({method: "dinext_booking.install.import_office_template",
                    args: {booking_location: location}, type: "POST", freeze: true})
                    .then(() => frappe.show_alert(__("The office template was imported.")));
            }, __("Import office template"));
        });
    },
});
