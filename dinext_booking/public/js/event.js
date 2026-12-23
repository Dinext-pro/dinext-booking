frappe.ui.form.on("Event", {refresh(frm) {
    if (frm.is_new()) return;
    frappe.call({method:"dinext_booking.api.v1.configuration.get_capabilities", type:"GET", quiet:true, freeze:false})
        .then(({message}) => {
            if (!message || !message.calendar) return;
            if (!message.administrator && !message.operations?.length) return;
            frm.add_custom_button(__("Select a resource"), () => {
                window.location.assign("/app/resource-booking?event=" + encodeURIComponent(frm.doc.name));
            });
        }).catch(() => {});
}});
