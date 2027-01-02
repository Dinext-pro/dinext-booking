frappe.pages["booking-plan-editor"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: __("Booking Plan Editor"), single_column: true});
    frappe.require(["dinext_booking_desk.bundle.css", "dinext_booking_editor.bundle.js"], () =>
        window.dinextBookingEditor(page)
    );
};
