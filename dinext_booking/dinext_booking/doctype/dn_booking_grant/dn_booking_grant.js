frappe.ui.form.on("DN Booking Grant", {
    setup(frm) {
        frm.set_df_property("operation", "context", "Dinext Booking");
    }
});
