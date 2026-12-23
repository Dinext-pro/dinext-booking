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
    const {location,resource,portal,restricted,editor}=data;
    cy.task("cleanupBooking",{location,resource,portal,restricted,editor},{log:false,timeout:100000});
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

it("VISIT-07 extends a future confirmed reservation from My bookings",()=>{
    cy.login(data.portal,data.password);
    visitBooking();
    const fourHours=4*60*60*1000;
    const start=new Date(Date.parse(data.starts_at)+fourHours);
    const end=new Date(Date.parse(data.ends_at)+fourHours);
    const extended=new Date(end.getTime()+30*60*1000).toISOString();
    cy.call(API+"bookings.create",{
        data:{timezone:"UTC",starts_at:start.toISOString(),ends_at:end.toISOString(),items:[{resource:data.resource}]},
        request_id:crypto.randomUUID(),
    },"POST").its("body.message.bookings.0").then(booking=>{
        cy.visit("/booking/reservation/"+booking);
        cy.get(".dn-record").within(()=>{
            cy.contains("button","Extend booking").click();
            cy.get('input[type="datetime-local"]').clear().type(extended.slice(0,16));
            cy.get("form").contains("button","Extend booking").click();
        });
        cy.contains('[role="status"]',"The booking was extended.").should("be.visible");
        cy.call(API+"bookings.get",{booking}).its("body.message.ends_at").should("eq",extended.replace(".000",""));
    });
});

it("AT-20 publishes a replacement plan and preserves the existing reservation",()=>{
    cy.login(data.portal,data.password);
    visitBooking();
    const twoHours=2*60*60*1000;
    cy.call(API+"bookings.create",{
        data:{timezone:"UTC",starts_at:new Date(Date.parse(data.starts_at)+twoHours).toISOString(),
            ends_at:new Date(Date.parse(data.ends_at)+twoHours).toISOString(),items:[{resource:data.resource}]},
        request_id:crypto.randomUUID(),
    },"POST").its("body.message.bookings.0").as("existing");
    cy.login(data.editor,data.password);
    cy.visit("/app/booking-plan-editor");
    cy.get('[data-cy="editor-location"]').select(data.location);
    cy.get('[data-cy="editor-new"]').click();
    cy.get('[data-cy="plan-canvas"] canvas').should("exist");
    cy.get('[data-cy="editor-save"]').should("be.enabled");
    cy.get('[data-cy="editor-publish"]').click();
    cy.contains("Plan published.").should("be.visible");
    cy.login(data.portal,data.password);
    visitBooking();
    cy.get("svg.dn-map [role=button]").should("have.length",1);
    cy.get("@existing").then(booking=>{
        cy.call(API+"bookings.get",{booking}).its("body.message.items.0.resource").should("eq",data.resource);
    });
});

it("AT-01 imports the selected page of a PDF, places resources and publishes",()=>{
    cy.login(data.editor,data.password);
    cy.visit("/app/booking-plan-editor");
    cy.get('[data-cy="editor-location"]').select(data.location);
    cy.get('[data-cy="editor-new"]').click();
    cy.get('[data-cy="editor-file"]').selectFile({
        contents:Cypress.Buffer.from(data.pdf,"base64"),fileName:"booking-floor.pdf",mimeType:"application/pdf",
    });
    cy.contains("label","PDF page").find("input").clear().type("2");
    cy.get('[data-cy="editor-upload"]').click();
    cy.get('[data-cy="editor-publish"]',{timeout:60000}).should("be.enabled");
    cy.contains("button","Place in a grid").click();
    cy.contains("button","Undo").should("be.enabled").click();
    cy.contains("button","Redo").should("be.enabled").click();
    cy.get('[data-cy="editor-publish"]').click();
    cy.contains("Plan published.").should("be.visible");
    cy.login(data.portal,data.password);
    visitBooking();
    cy.get("svg.dn-map [role=button]").should("have.length",2);
    cy.get("svg.dn-map [role=button]").last().should("have.attr","aria-label").and("include",data.unmapped_label);
    cy.get("svg.dn-map image").invoke("attr","href").then(href=>{
        cy.window().then(async win=>{
            const image=await win.createImageBitmap(await (await win.fetch(href)).blob());
            const canvas=win.document.createElement("canvas");
            const context=canvas.getContext("2d");
            context.drawImage(image,0,0);
            const [red,,blue]=context.getImageData(10,10,1,1).data;
            expect(blue).to.be.greaterThan(red);
        });
    });
});

if(Cypress.env("desktopSmoke")){
    it("SYS-10 loads the Dinext Desk, theme, app grid, Raven icon and Inter",()=>{
        cy.clearAllCookies({log:false});
        cy.request({method:"POST",url:"/api/method/login",body:{usr:data.editor,pwd:data.password},log:false});
        cy.visit("/app/dinext");
        cy.location("pathname").should("eq","/app/dinext");
        cy.get(".desk-page").should("be.visible");
        cy.document().then(doc=>{
            const sheets=[...doc.styleSheets].map(sheet=>sheet.href).filter(href=>href?.includes("/assets/"));
            expect(sheets.length).to.be.greaterThan(0);
            cy.wrap(sheets).each(href=>cy.request(href).its("status").should("eq",200));
        });
        cy.visit("/apps");
        cy.get(".apps-container > .apps").should("have.css","display","grid").and("be.visible");
        cy.get('.app-logo[app-name="raven_cloud"] img').should("be.visible").and(($img)=>{
            expect(new URL($img[0].src).pathname).to.match(/\.png$/);
            expect($img[0].naturalWidth).to.be.greaterThan(0);
        });
        cy.get(".app-title").first().invoke("css","font-family").should("include","Inter");
        cy.get('link[rel="stylesheet"][href*="/website_theme/"]').first().invoke("attr","href").then(href=>
            cy.request(href).its("status").should("eq",200));
        cy.request("/assets/frappe/css/fonts/inter/inter.css").its("status").should("eq",200);
        cy.request("/assets/frappe/css/fonts/inter/InterVariable.woff2").its("status").should("eq",200);
    });
}
