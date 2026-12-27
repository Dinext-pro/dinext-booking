frappe.ui.form.on("DN Booking Grant", {
    setup(frm) {
        const options = frm.get_docfield("operation").options.split("\n").map(value => ({
            value,
            label: frappe.utils.escape_html(__(value, null, "Dinext Booking")),
        }));
        frm.set_df_property("operation", "options", options);
    }
});
