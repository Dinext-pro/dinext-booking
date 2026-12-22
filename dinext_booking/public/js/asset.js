frappe.ui.form.on("Asset", {refresh(frm) {
    if (frm.is_new()) return;
    frappe.call({method:"dinext_booking.api.v1.configuration.get_capabilities", type:"GET", quiet:true, freeze:false})
        .then(({message}) => {
            if (!message || !message.operations.includes('View Reports') || message.administrator) return;
            if (!message.administrator && !message.operations?.length) return;
            frm.add_custom_button(__("View resource bookings"), () => {
                window.location.assign("/app/resource-booking?asset=" + encodeURIComponent(frm.doc.name));
            });
        }).catch(() => {});
}});
