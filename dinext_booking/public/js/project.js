frappe.ui.form.on("Project", {refresh(frm) {
    if (frm.is_new()) return;
    frappe.call({method:"dinext_booking.api.v1.configuration.get_capabilities", type:"GET", quiet:true, freeze:false})
        .then(({message}) => {
            if (!message || !message.projects) return;
            if (!message.administrator && !message.operations?.length) return;
            frm.add_custom_button(__("Book project resources"), () => {
                window.location.assign("/app/resource-booking?project=" + encodeURIComponent(frm.doc.name));
            });
        }).catch(() => {});
}});
