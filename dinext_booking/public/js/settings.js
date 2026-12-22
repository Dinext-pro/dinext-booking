frappe.ui.form.on("DN Booking Settings", {refresh(frm) {
    frm.add_custom_button(__("Import office template"), () => {
        frappe.prompt([{fieldname:"location",label:__("Location"),fieldtype:"Link",options:"DN Booking Location",reqd:1}], ({location}) => {
            frappe.call({method:"dinext_booking.install.import_office_template", args:{booking_location:location}, type:"POST", freeze:true})
                .then(() => frappe.show_alert(__("The office template was imported.")));
        }, __("Import office template"));
    });
}});
