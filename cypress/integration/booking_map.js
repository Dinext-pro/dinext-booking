const API="dinext_booking.api.v1.";
let data;
const visitBooking=()=>cy.visit("/booking");
const chooseSlot=()=>{
    cy.get('[data-cy="booking-location"]').select(data.location);
    cy.get('[data-cy="booking-start"]').clear().type(data.start_local);
    cy.get('[data-cy="booking-end"]').clear().type(data.end_local);
    cy.contains("button","Find resources").click();
};

before(()=>cy.task("seedBooking",null,{log:false,timeout:100000}).then(fixture=>{data=fixture;}));
after(()=>{if(data){
    const {password: unusedPassword, ...references} = data;
    cy.task("cleanupBooking",references,{log:false,timeout:100000});
}});


it("AT-12 shows the map to the authorized portal user without Employee",()=>{
    cy.login(data.portal,data.password);
    visitBooking();
    cy.get('svg.dn-map [role="button"]').should("have.length",1);
    cy.get('svg.dn-map image').should("have.attr","href").and("include","maps.get_background");
});

it("AT-11 prevents direct access to the plan and private background",()=>{
    cy.login(data.restricted,data.password);
    visitBooking();
    cy.get('[data-cy="booking-location"] option').should("have.length",1);
    cy.call(API+"maps.get_published",{location:data.location}).its("status").should("eq",403);
    cy.call(API+"maps.get_background",{plan:data.published_plan}).its("status").should("eq",403);
});

it("AT-02 books a resource from its shape and shows the confirmed position",()=>{
    cy.login(data.portal,data.password);
    visitBooking();
    chooseSlot();
    cy.get("svg.dn-map [role=button]").first().should("have.attr","aria-label").and("include",data.label);
    cy.get("svg.dn-map [role=button]").first().click();
    cy.get('[data-cy="booking-add"]').click();
    cy.get('[data-cy="booking-confirm"]').click();
    cy.contains('[role="status"]',"The booking is confirmed.").should("be.visible");
    cy.get(".dn-record").should("contain",data.label);
});

it("VIEW-01 keeps the chosen interval when moving from map to list",()=>{
    cy.login(data.portal,data.password);
    visitBooking();
    chooseSlot();
    cy.contains("button","List").click();
    cy.get('[data-cy="booking-start"]').should("have.value",data.start_local);
    cy.get('[data-cy="booking-end"]').should("have.value",data.end_local);
    cy.contains(".dn-resource-list button",data.label).should("be.visible");
});

it("VIEW-06 selects a mapped resource using the keyboard",()=>{
    cy.login(data.portal,data.password);
    visitBooking();
    cy.get("svg.dn-map [role=button]").first().focus().trigger("keydown",{key:"Enter"});
    cy.get(".dn-details h2").should("contain",data.label);
});

it("VIEW-05 opens the same reservation flow on a phone-sized screen",()=>{
    cy.viewport(390,844);
    cy.login(data.portal,data.password);
    visitBooking();
    cy.contains("button","Show list").click();
    cy.contains(".dn-resource-list button",data.label).click();
    cy.get(".dn-details h2").should("be.visible");
});

it("AT-20 opens a new draft with the published resource preserved",()=>{
    cy.login(data.editor,data.password);
    cy.visit("/app/booking-plan-editor");
    cy.get('[data-cy="editor-location"]').select(data.location);
    cy.get('[data-cy="editor-new"]').click();
    cy.get('[data-cy="plan-canvas"] canvas').should("exist");
    cy.get('[data-cy="editor-save"]').should("be.enabled");
});
