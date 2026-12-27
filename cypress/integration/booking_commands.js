const base = "dinext_booking.api.v1.";
const method = name => new RegExp("/api/method/dinext_booking\\.api\\.v1\\." + name.replace(".", "\\.") + "$");
let fixture;

before(() => cy.task("seedBookingCommands", null, {log: false, timeout: 100000}).then(data => {
    fixture = data;
}));

after(() => {
    if (fixture) {
        const {location, resource, portal, restricted, editor} = fixture;
        cy.task("cleanupBookingCommands", {location, resource, portal, restricted, editor},
            {log: false, timeout: 100000});
    }
});

function chooseBookingSlot(start = fixture.start_local, end = fixture.end_local) {
    cy.get('[data-cy="booking-location"]').select(fixture.location);
    cy.get('[data-cy="booking-start"]').clear().type(start);
    cy.get('[data-cy="booking-end"]').clear().type(end);
    cy.contains("button", "Find resources").click();
}

function openCatalog() {
    cy.login(fixture.portal, fixture.password);
    cy.visit("/booking");
    chooseBookingSlot();
    cy.contains("nav button", "List").click();
}

function addResource(label) {
    cy.contains(".dn-resource-list button", label).click();
    cy.get('[data-cy="booking-add"]').click();
}

it("AT-04 offers an eligible substitute and leaves the entire bundle free after a conflict", () => {
    const {kit, spare, replay} = fixture.command_resources;
    openCatalog();
    addResource(replay.label);
    addResource(kit.label);
    cy.task("occupyBookingKit", {user: fixture.restricted, resource: kit.id}).should("eq", "Confirmed");
    cy.intercept("POST", method("bookings.create")).as("failedBundle");
    cy.get('[data-cy="booking-confirm"]').click();
    cy.wait("@failedBundle").its("response.statusCode").should("eq", 409);
    cy.contains('[role="alert"]', "no longer available").should("be.visible");
    cy.call(base + "availability.get", {location: fixture.location, starts_at: fixture.starts_at, ends_at: fixture.ends_at})
        .its("body.message.resources").should(rows => {
            expect(rows.find(row => row.id === replay.id).state).to.eq("free");
        });
    cy.contains("button", spare.label).click();
    cy.get(".dn-bundle").should("contain", spare.label).and("not.contain", kit.label);
});

it("AT-07 keeps the original reservation active while a move awaits approval", () => {
    cy.login(fixture.portal, fixture.password);
    cy.visit("/booking/reservation/" + fixture.existing_move);
    cy.contains(".dn-record button", "Move booking").click();
    chooseBookingSlot(fixture.moved_start, fixture.moved_end);
    cy.contains("button", "Submit move").click();
    cy.contains('[role="status"]', "The booking is waiting for approval.").should("be.visible");
    cy.call(base + "bookings.get", {booking: fixture.existing_move}).its("body.message").should(data => {
        expect(data).to.include({starts_at: fixture.starts_at, status: "Confirmed", has_move: true});
    });
});

it("AT-08 releases all held resources after the assigned reviewer rejects a bundle", () => {
    openCatalog();
    addResource(fixture.command_resources.review.label);
    addResource(fixture.command_resources.spare.label);
    cy.intercept("POST", method("bookings.create")).as("approvalBundle");
    cy.get('[data-cy="booking-confirm"]').click();
    cy.wait("@approvalBundle").its("response.body.message").then(({request, bookings, status}) => {
        expect(status).to.eq("Pending Approval");
        const booking = bookings[0];
        cy.task("findBookingApproval", {request, reviewer: fixture.editor}).then(taskName => {
            expect(taskName).to.be.a("string");
            cy.login(fixture.editor, fixture.password);
            cy.visit("/booking");
            cy.call("dinext_common.workflow_approval.api.vote", {task_name: taskName, action: "Reject",
                comment: "Synthetic rejection", request_id: crypto.randomUUID()}, "POST").its("status").should("eq", 200);
        });
        cy.login(fixture.portal, fixture.password);
        cy.visit("/booking/reservation/" + booking);
        cy.get(".dn-record header").should("contain", "Cancelled");
        cy.call(base + "availability.get", {location: fixture.location, starts_at: fixture.starts_at, ends_at: fixture.ends_at})
            .its("body.message.resources").should(rows => {
                for (const name of ["review", "spare"]) {
                    expect(rows.find(row => row.id === fixture.command_resources[name].id).state).to.eq("free");
                }
            });
    });
});

it("AT-09 marks the occupied third occurrence in the series preview without submitting", () => {
    openCatalog();
    addResource(fixture.label);
    cy.contains("label", "Repeat").find("select").select("WEEKLY");
    cy.contains("label", "Occurrences").find("input").clear().type("3");
    cy.contains("button", "Preview series").click();
    cy.get(".dn-bundle ol li").should("have.length", 3).then(rows => {
        expect(rows[0].textContent).not.to.include("Exclude this date");
        expect(rows[1].textContent).not.to.include("Exclude this date");
        expect(rows[2].textContent).to.include("Exclude this date");
    });
});

it("AT-21 returns the original result when the browser resends the same confirmation", () => {
    openCatalog();
    addResource(fixture.command_resources.replay.label);
    cy.intercept("POST", method("bookings.create")).as("confirmation");
    cy.get('[data-cy="booking-confirm"]').click();
    cy.wait("@confirmation").then(({request, response}) => {
        expect(response.statusCode).to.eq(200);
        cy.call(base + "bookings.create", request.body, "POST")
            .its("body.message").should("deep.equal", response.body.message);
    });
});
