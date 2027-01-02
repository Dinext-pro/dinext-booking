frappe.ui.form.on("DN Booking Location", {
    async refresh(frm) {
        if (frm.bookingTimezones) return;
        const {message} = await frappe.call({
            method: "frappe.core.doctype.user.user.get_timezones", type: "GET",
        });
        frm.bookingTimezones = message.timezones;
        frm.get_field("timezone").set_data(frm.bookingTimezones);
    },
});
