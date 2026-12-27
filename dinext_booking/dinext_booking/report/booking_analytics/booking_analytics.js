frappe.query_reports["Booking Analytics"] = {
    filters: [
        {
            fieldname: "group_by",
            label: __("Group By"),
            fieldtype: "Select",
            options: [
                {value: "Day", label: __("Day")},
                {value: "Status", label: __("Status", null, "Dinext Booking")},
                {value: "Booking Location", label: __("Booking Location")},
                {value: "Resource Type", label: __("Resource Type", null, "Dinext Booking")},
            ],
            default: "Day",
            reqd: 1,
            dashboard_config: {read_only: 1},
        },
        {
            fieldname: "from_date",
            label: __("From Date", null, "Dinext Booking"),
            fieldtype: "Date",
            depends_on: "eval:doc.group_by !== 'Resource Type'",
        },
        {
            fieldname: "to_date",
            label: __("To Date", null, "Dinext Booking"),
            fieldtype: "Date",
            depends_on: "eval:doc.group_by !== 'Resource Type'",
        },
    ],
};
