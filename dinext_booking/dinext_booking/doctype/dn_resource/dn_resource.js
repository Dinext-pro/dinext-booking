frappe.ui.form.on("DN Resource", {
    setup(frm) {
        frm.set_query("feature", "features", () => ({
            query: "dinext_booking.api.v1.choices.resource_features",
            filters: {resource_type: frm.doc.resource_type},
        }));
        frm.get_field("features").grid.get_field("value").get_query = (_doc, cdt, cdn) => ({
            query: "dinext_booking.api.v1.choices.feature_value_options",
            params: {resource_type: frm.doc.resource_type, feature: locals[cdt]?.[cdn]?.feature},
            translate_values: false,
        });
    },
    refresh(frm) {
        if (frm.is_new() || !frm.doc.qr_token) return;
        frm.add_custom_button(__("Open resource QR"), () => {
            const query = new URLSearchParams({resource: frm.doc.name});
            window.open("/api/method/dinext_booking.api.v1.resources.get_qr?" + query, "_blank", "noopener");
        });
    }
});

async function booking_feature_options(frm, row) {
    if (!row.feature || !frm.doc.resource_type) return {type: null, options: []};
    const {message} = await frappe.call({
        method: "dinext_booking.api.v1.choices.feature_values", type: "GET",
        args: {resource_type: frm.doc.resource_type, feature: row.feature},
    });
    return message;
}

async function refresh_booking_feature_row(frm, cdt, cdn) {
    const row = locals[cdt][cdn];
    const gridRow = frm.get_field("features").grid.get_row(cdn);
    gridRow?.on_grid_fields_dict.value?.set_data([]);
    gridRow?.grid_form?.fields_dict.value?.set_data([]);
    if (!gridRow?.grid_form || !frm.perm[0].write) return;
    const feature = row.feature;
    const definition = await booking_feature_options(frm, row);
    if (row.feature !== feature) return;
    const multiple = definition.type === "Multiple Choice";
    gridRow.toggle_editable("value", !multiple);
    gridRow.toggle_display("choose_values", multiple);
}

frappe.ui.form.on("DN Resource Feature Value", {
    form_render: refresh_booking_feature_row,
    feature: refresh_booking_feature_row,
    async choose_values(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        const definition = await booking_feature_options(frm, row);
        if (definition.type !== "Multiple Choice") return;
        let saved;
        try {
            saved = JSON.parse(row.value || "[]");
        } catch {
            saved = [];
        }
        frappe.prompt({
            fieldname: "values", label: __("Value"), fieldtype: "MultiSelectList",
            placeholder: __("Select"),
            input_class: "w-100",
            get_data: () => definition.options.map(option => ({...option, description: ""})),
            default: Array.isArray(saved) ? saved : [],
        }, ({values}) => frappe.model.set_value(cdt, cdn, "value", JSON.stringify(values || [])),
        __("Choose characteristic values"));
    },
});
