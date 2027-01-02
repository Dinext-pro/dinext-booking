frappe.ui.form.on("DN Booking Policy", {
    setup(frm) {
        const value = frm.get_field("rules").grid.get_field("value");
        value.get_query = (_doc, cdt, cdn) => {
            const rule = locals[cdt]?.[cdn] || {};
            return {query: "dinext_booking.api.v1.choices.policy_values",
                params: {setting: rule.setting, mode: rule.mode}, translate_values: false};
        };
    },
});

frappe.ui.form.on("DN Booking Policy Rule", {
    setting(frm, cdt, cdn) {
        const row = frm.get_field("rules").grid.get_row(cdn);
        row?.on_grid_fields_dict.value?.set_data([]);
        row?.grid_form?.fields_dict.value?.set_data([]);
    },
});
