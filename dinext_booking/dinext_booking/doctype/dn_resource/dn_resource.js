frappe.ui.form.on("DN Resource", {
    refresh(frm) {
        if (frm.is_new() || !frm.doc.qr_token) return;
        frm.add_custom_button(__("Open resource QR"), () => {
            const query = new URLSearchParams({resource: frm.doc.name});
            window.open("/api/method/dinext_booking.api.v1.resources.get_qr?" + query, "_blank", "noopener");
        });
    }
});
