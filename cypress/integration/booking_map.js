const API = "dinext_booking.api.v1.";
const SHAPES = 'svg.dn-map [role="button"]';
const LOCATION = '[data-cy="booking-location"]';
const PLAN = '[data-cy="editor-versions"]';
const SAVE = '[data-cy="editor-save"]';
const PUBLISH = '[data-cy="editor-publish"]';
let data;

const visitBooking = (fixture = data) => cy.visit("/booking?location=" + encodeURIComponent(fixture.location));

function chooseSlot(hours = 0) {
    const offset = hours * 60 * 60 * 1000;
    const toLocal = value => new Date(Date.parse(value) + offset).toISOString().slice(0, 16);
    cy.get(LOCATION).select(data.location);
    cy.get('[data-cy="booking-start"]').clear().type(toLocal(data.starts_at));
    cy.get('[data-cy="booking-end"]').clear().type(toLocal(data.ends_at));
    cy.contains("button", "Find resources").click();
}

function uploadPdf(fixture, page) {
    cy.get('[data-cy="editor-file"]').selectFile({
        contents: Cypress.Buffer.from(fixture.pdf, "base64"),
        fileName: "booking-floor.pdf",
        mimeType: "application/pdf",
    });
    cy.contains("label", "PDF page").find("input").clear().type(String(page));
    cy.get('[data-cy="editor-upload"]').click();
    cy.get(PUBLISH, {timeout: 60000}).should("be.enabled");
}

function editPlan(fixture) {
    cy.login(fixture.editor, fixture.password);
    cy.visit("/app/booking-plan-editor");
    cy.get('[data-cy="editor-location"]').select(fixture.location);
    cy.get('[data-cy="editor-new"]').click();
    cy.get('[data-cy="plan-canvas"] canvas').should("exist");
    return cy.get(PLAN).invoke("val").should("not.be.empty");
}

function selectDesk(fixture, plan) {
    cy.call(API + "maps.get_editor", {plan}).its("body.message").then(editor => {
        const object = editor.objects.find(shape => shape.resource === fixture.resource);
        expect(object).to.exist;
        cy.get('[data-cy="plan-canvas"] canvas').first().then(canvas => {
            const scale = Math.min(1, canvas.width() / editor.width);
            cy.wrap(canvas).click(Math.round(object.x * scale), Math.round(object.y * scale));
        });
    });
    cy.get('[data-cy="shape-resource"]').should("have.value", fixture.resource);
}

function assertBackgroundColor(dominant, other) {
    cy.get("svg.dn-map image").invoke("attr", "href").then(href => {
        cy.window().then(async win => {
            const response = await win.fetch(href);
            expect(response.ok).to.equal(true);
            const picture = await win.createImageBitmap(await response.blob());
            const canvas = win.document.createElement("canvas");
            const context = canvas.getContext("2d");
            context.drawImage(picture, 0, 0);
            const color = context.getImageData(10, 10, 1, 1).data;
            expect(color[dominant]).to.be.greaterThan(color[other] + 100);
        });
    });
}

function bookDesk(hours) {
    chooseSlot(hours);
    cy.get(SHAPES).first().should("have.attr", "aria-label").and("include", data.label);
    cy.get(SHAPES).first().click();
    cy.get('[data-cy="booking-add"]').click();
    cy.get('[data-cy="booking-confirm"]').click();
    cy.contains('[role="status"]', "The booking is confirmed.").should("be.visible");
    cy.get(".dn-record").should("contain", data.label);
}

function publishPlan(button = PUBLISH) {
    cy.get(button).click();
    cy.contains('[role="status"]', "Plan published.").should("be.visible");
}

function cleanup(fixture) {
    if (!fixture) return;
    const {password, pdf, ...records} = fixture;
    cy.task("cleanupBooking", records, {log: false, timeout: 100000});
}

before(() => cy.task("seedBooking", null, {log: false, timeout: 100000}).then(fixture => { data = fixture; }));
after(() => cleanup(data));

it("ACL-01 redirects Guest to login and denies the published plan and both file routes", () => {
    cy.clearAllCookies({log: false});
    cy.request({
        url: "/booking?location=" + encodeURIComponent(data.location),
        followRedirect: false, failOnStatusCode: false,
    }).then(response => {
        expect(response.status).to.be.oneOf([302, 303]);
        expect(response.headers.location).to.include("/login");
    });
    cy.call(API + "maps.get_published", {location: data.location}).its("status").should("eq", 403);
    cy.call(API + "maps.get_background", {plan: data.published_plan}).its("status").should("eq", 403);
    cy.request({url: data.private_file_path, failOnStatusCode: false, followRedirect: false})
        .its("status").should("be.oneOf", [403, 404]);
});

it("AT-11 prevents access to a restricted floor through the direct link and file routes", () => {
    cy.login(data.portal, data.password);
    visitBooking();
    cy.get(SHAPES).first().should("have.attr", "aria-label").and("include", data.label);
    cy.call(API + "maps.get_background", {plan: data.published_plan}).its("status").should("eq", 200);
    cy.login(data.restricted, data.password);
    visitBooking();
    cy.get(LOCATION).should("have.value", "").find("option").should("have.length", 1);
    cy.get("svg.dn-map").should("not.exist");
    cy.call(API + "maps.get_published", {location: data.location}).its("status").should("eq", 403);
    cy.call(API + "maps.get_background", {plan: data.published_plan}).its("status").should("eq", 403);
    cy.request({url: data.private_file_path, failOnStatusCode: false, followRedirect: false})
        .its("status").should("be.oneOf", [403, 404]);
});

it("AT-12 confirms a reservation for a Website User without an Employee record", () => {
    cy.login(data.portal, data.password);
    visitBooking();
    bookDesk(3);
    cy.call(API + "bookings.list_my").its("body.message").should(bookings => {
        const start = new Date(Date.parse(data.starts_at) + 3 * 60 * 60 * 1000).toISOString().replace(".000", "");
        const booking = bookings.find(row => row.starts_at === start);
        expect(booking?.status).to.equal("Confirmed");
        expect(booking.items.map(item => item.resource)).to.include(data.resource);
    });
    cy.request("/api/method/frappe.auth.get_logged_user").its("body.message").should("eq", data.portal);
});

it("AT-02 books a resource on the map and updates its occupancy", () => {
    cy.login(data.portal, data.password);
    visitBooking();
    bookDesk(0);
    cy.contains(".dn-pills button", /^Map$/).click();
    cy.get(SHAPES).first().should("have.attr", "aria-label", data.label + " · My booking");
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

it("AT-20 publishes a new background and preserves the original reservation resource", () => {
    cy.login(data.portal, data.password);
    visitBooking();
    const offset = 5 * 60 * 60 * 1000;
    cy.call(API + "bookings.create", {
        data: {timezone: "UTC", starts_at: new Date(Date.parse(data.starts_at) + offset).toISOString(),
            ends_at: new Date(Date.parse(data.ends_at) + offset).toISOString(), items: [{resource: data.resource}]},
        request_id: crypto.randomUUID(),
    }, "POST").its("body.message.bookings.0").as("existing");
    editPlan(data);
    uploadPdf(data, 1);
    publishPlan();
    cy.login(data.portal, data.password);
    visitBooking();
    cy.get(SHAPES).should("have.length", 1);
    assertBackgroundColor(0, 2);
    cy.call(API + "maps.get_published", {location: data.location})
        .its("body.message.id").should("not.eq", data.published_plan);
    cy.get("@existing").then(booking => {
        cy.call(API + "bookings.get", {booking}).its("body.message.items.0.resource").should("eq", data.resource);
    });
});

it("AT-01 imports a selected PDF page, places resources in a grid and publishes the plan", () => {
    editPlan(data);
    uploadPdf(data, 2);
    cy.contains("button", "Place in a grid").click();
    publishPlan();
    cy.login(data.portal, data.password);
    visitBooking();
    cy.get(SHAPES).should("have.length", 2);
    cy.get(SHAPES).last().should("have.attr", "aria-label").and("include", data.unmapped_label);
    assertBackgroundColor(2, 0);
});

it("MAP-02 reports a corrupt background and leaves the visible plan intact", () => {
    editPlan(data).then(draft => {
        cy.get('[data-cy="editor-file"]').selectFile({
            contents: Cypress.Buffer.from("%PDF-1.7\ninvalid document"),
            fileName: "invalid.pdf", mimeType: "application/pdf",
        });
        cy.get('[data-cy="editor-upload"]').click();
        cy.contains("The background could not be processed.", {timeout: 60000}).should("be.visible");
        cy.get(PUBLISH).should("be.disabled");
        cy.call(API + "maps.get_published", {location: data.location}).its("body.message.id").should("not.eq", draft);
    });
});

it("MAP-04 saves rotated and resized geometry while zoom remains a view control", () => {
    editPlan(data).then(plan => {
        selectDesk(data, plan);
        cy.contains("label", /^Width$/).find("input").clear().type("110").blur();
        cy.contains("label", /^Rotation$/).find("input").clear().type("45").blur();
        cy.get('[aria-label="Zoom in"]').click();
        cy.contains("button", "125%").should("be.visible").click();
        cy.contains("button", "100%").should("be.visible");
        publishPlan();
    });
    cy.login(data.portal, data.password);
    visitBooking();
    cy.get(SHAPES).first().find("rect").should(rect => {
        expect(rect).to.have.attr("width", "110");
        expect(rect).to.have.attr("transform", "rotate(45 180 130)");
    });
});

it("MAP-05 undoes and restores an object edit before saving it", () => {
    editPlan(data).then(plan => {
        selectDesk(data, plan);
        cy.get('[data-cy="shape-label"]').clear().type("Updated booking test label").blur();
        cy.contains("button", /^Undo$/).click();
        cy.get('[data-cy="shape-label"]').should("have.value", data.label);
        cy.contains("button", /^Redo$/).click();
        cy.get('[data-cy="shape-label"]').should("have.value", "Updated booking test label");
        cy.get(SAVE).click();
        cy.contains('[role="status"]', "Draft saved.").should("be.visible");
        cy.call(API + "maps.get_editor", {plan}).its("body.message.objects.0.label")
            .should("eq", "Updated booking test label");
    });
});

it("MAP-09 allows one competing save at a revision and rejects the stale editor", () => {
    editPlan(data).then(plan => {
        cy.call(API + "maps.get_editor", {plan}).its("body.message").then(draft => {
            cy.window().then(async win => {
                const save = label => win.fetch("/api/method/" + API + "maps.save_draft", {
                    method: "POST",
                    headers: {"Content-Type": "application/json", "X-Frappe-CSRF-Token": win.frappe.csrf_token},
                    body: JSON.stringify({plan, revision: draft.revision, layers: draft.layers,
                        objects: [{...draft.objects[0], label}, ...draft.objects.slice(1)]}),
                });
                const results = await Promise.all([save("First writer"), save("Second writer")]);
                expect(results.map(response => response.status).sort()).to.deep.eq([200, 409]);
                const winner = await results.find(response => response.ok).json();
                return winner.message.objects[0].label;
            }).then(winningLabel => {
                cy.call(API + "maps.get_editor", {plan}).its("body.message.objects.0.label").should("eq", winningLabel);
            });
            cy.get(SAVE).click();
            cy.contains('[role="alert"]', "This plan changed. Reload it before continuing.").should("be.visible");
        });
    });
});

it("MAP-10 restores an archived plan through the editor and switches the active plan", () => {
    editPlan(data).then(replacement => {
        cy.call(API + "maps.get_published", {location: data.location}).its("body.message.id").then(previous => {
            publishPlan();
            cy.call(API + "maps.get_published", {location: data.location}).its("body.message.id").should("eq", replacement);
            cy.get(PLAN).select(previous);
            cy.contains("button", "Restore version").click();
            cy.contains('[role="status"]', "Plan published.").should("be.visible");
            cy.call(API + "maps.get_published", {location: data.location}).its("body.message.id").should("eq", previous);
            cy.call(API + "maps.get_editor", {plan: replacement}).its("body.message.status").should("eq", "Archived");
        });
    });
});

it("AT-22 rejects the next request after a signed-in user's view grant is withdrawn", () => {
    cy.login(data.portal, data.password);
    visitBooking();
    cy.get(SHAPES).should("have.length", 2);
    cy.call(API + "maps.get_published", {location: data.location}).its("body.message.id").as("shownPlan");
    cy.login(data.editor, data.password);
    cy.visit("/app/booking-plan-editor");
    cy.get('[data-cy="editor-location"]').should("be.visible");
    cy.window().then(win => {
        cy.request({method: "PUT", url: "/api/resource/DN%20Booking%20Grant/" + data.view_grant,
            headers: {"X-Frappe-CSRF-Token": win.frappe.csrf_token}, body: {enabled: 0}})
            .its("body.data.enabled").should("eq", 0);
    });
    cy.login(data.portal, data.password);
    cy.call(API + "maps.get_published", {location: data.location}).its("status").should("eq", 403);
    cy.get("@shownPlan").then(plan => cy.call(API + "maps.get_background", {plan}).its("status").should("eq", 403));
    visitBooking();
    cy.get(LOCATION).find("option").should("have.length", 1);
    cy.get("svg.dn-map").should("not.exist");
});

describe("Bulk placement", () => {
    let batch;
    before(() => cy.task("seedBooking", "batch", {log: false, timeout: 100000}).then(fixture => { batch = fixture; }));
    after(() => cleanup(batch));

    it("MAP-06 publishes 30 unique resource links and placements in one grid", () => {
        editPlan(batch);
        cy.contains("button", "Place in a grid").click();
        cy.contains("button", "Place in a grid").click();
        cy.contains('[role="status"]', "All matching resources are already on the plan.").should("be.visible");
        publishPlan();
        cy.login(batch.portal, batch.password);
        visitBooking(batch);
        cy.get(SHAPES).should("have.length", 30);
        cy.call(API + "maps.get_published", {location: batch.location}).its("body.message.objects").should(objects => {
            expect(new Set(objects.map(shape => shape.resource)).size).to.eq(30);
            expect(new Set(objects.map(shape => shape.object_key)).size).to.eq(30);
            expect(new Set(objects.map(({x, y}) => x + ":" + y)).size).to.eq(30);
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
