Cypress.Commands.add("login", (username, password) => {
    cy.session(username, () => {
        cy.request({method:"POST",url:"/api/method/login",body:{usr:username,pwd:password},log:false})
            .its("status").should("eq",200);
    }, {cacheAcrossSpecs:false, validate(){
        cy.request("/api/method/frappe.auth.get_logged_user").its("body.message").should("eq",username);
    }});
});

Cypress.Commands.add("call", (method, args={}, type="GET", csrf) => {
    const url="/api/method/"+method;
    const request = (token)=>cy.request({
        method:type, url, failOnStatusCode:false, headers:token?{"X-Frappe-CSRF-Token":token}:{},
        ...(type==="GET"?{qs:args}:{body:args}),
    });
    if(type==="GET"||csrf)return request(csrf);
    return cy.window().then(win => {
        const token = win.document.getElementById("dinext-booking-portal")?.dataset.csrf || win.frappe.csrf_token;
        return request(token);
    });
});

Cypress.Commands.add("bookingLink", (selector, name) => {
    cy.get(selector).should("be.enabled").clear().type(name, {parseSpecialCharSequences: false});
    return cy.get(selector).closest(".frappe-control").find(".awesomplete [role=option]:visible")
        .filter((_, node) => node.ownerDocument.defaultView.$(node).data("item.autocomplete")?.value === name)
        .should("have.length", 1).click();
});

Cypress.Commands.add("bookingReportDates", (from, to = from) => {
    for (const [fieldname, date] of [["from_date", from], ["to_date", to]]) {
        cy.window().then(win => {
            const page = win.frappe.pages["booking-operations"].page;
            return page.fields_dict[fieldname].set_value(date);
        });
    }
});
