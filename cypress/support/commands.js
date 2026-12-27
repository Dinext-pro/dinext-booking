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
