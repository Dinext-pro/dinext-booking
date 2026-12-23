frappe.pages["booking-operations"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: __("Booking Operations"), single_column: true});
    const element = document.createElement("div");
    page.body.get(0).appendChild(element);
    frappe.require(["dinext_booking.bundle.css", "dinext_booking.bundle.js"], () =>
        window["dinextBooking"].mount(element, "operations")
    );
};
