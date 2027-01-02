frappe.pages["booking-operations"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: __("Booking Operations"), single_column: true});
    frappe.require(["report.bundle.js", "dinext_booking_desk.bundle.css", "dinext_booking_operations.bundle.js"], () =>
        window.dinextBookingOperations(page)
    );
};
frappe.pages["booking-operations"].on_page_show = function (wrapper) {
    wrapper.page.bookingOperations?.setRoute();
};
