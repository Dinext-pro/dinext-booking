frappe.ui.form.on("DN Booking Settings", {
    setup(frm) {
        const operation = frm.get_field("role_actions").grid.get_docfield("operation");
        operation.context = "Dinext Booking";
        operation.formatter = (value) => frappe.utils.escape_html(__(value ?? "", null, operation.context));
    },
    refresh(frm) {
        frm.add_custom_button(__("Import office template"), () => {
            frappe.prompt([{fieldname:"location",label:__("Location"),fieldtype:"Link",options:"DN Booking Location",reqd:1}], ({location}) => {
                frappe.call({method:"dinext_booking.install.import_office_template", args:{booking_location:location}, type:"POST", freeze:true})
                    .then(() => frappe.show_alert(__("The office template was imported.")));
            }, __("Import office template"));
        });
    }
});
