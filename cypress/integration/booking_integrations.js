const API = "dinext_booking.api.v1.";
const calendarContext = "dinext_booking.integrations.calendar.event_context";
let data;

const visitSearch = (path) => {
    cy.visit(path);
    cy.get('[data-cy="booking-location"]').select(data.fixture.location);
    cy.get('[data-cy="booking-start"]').clear().type(data.fixture.start_local);
    cy.get('[data-cy="booking-end"]').clear().type(data.fixture.end_local);
    cy.contains("button", "Find resources").click();
};

const selectResource = (name) => {
    cy.contains("button", "List").click();
    cy.contains(".dn-resource-list button", name).click();
};

before(() => cy.task("seedBookingIntegrations", null, {log: false, timeout: 100000}).then(fixture => {
    data = fixture;
}));

after(() => {
    if (data) {
        const {location, resource, portal, restricted, editor} = data.fixture;
        const {events, project, project_role, workers, notes, project_booking} = data;
        cy.task("cleanupBookingIntegrations", JSON.stringify({
            fixture: {location, resource, portal, restricted, editor},
            events, project, project_role, workers, notes, project_booking,
        }), {log: false, timeout: 100000});
    }
});

it("AT-05 selects a room from the native Event and saves the room on the meeting", () => {
    const event = data.events[0];
    cy.login(data.fixture.editor, data.fixture.password);
    cy.visit("/app/event/" + encodeURIComponent(event));
    cy.contains("button", "Select a resource").click();
    cy.location("search").should("contain", "event=");
    cy.get('[data-cy="booking-location"]').select(data.fixture.location);
    selectResource(data.room.label);
    cy.get('[data-cy="booking-add"]').click();
    cy.get('[data-cy="booking-confirm"]').click();
    cy.contains('[role="status"]', "The booking is confirmed.").should("be.visible");
    cy.call(calendarContext, {event}).its("body.message.booking").should("be.a", "string").and("not.be.empty");
    cy.visit("/app/event/" + encodeURIComponent(event));
    cy.get('[data-fieldname="location"] input').should("have.value", data.room.label);
});

it("AT-06 reverts the native calendar drop when the new interval is occupied", () => {
    const name = data.events[1];
    cy.login(data.fixture.editor, data.fixture.password);
    cy.visit("/app/event/view/calendar/default");
    cy.window().its("cur_list.calendar.$cal").should("exist").then(calendar => {
        calendar.fullCalendar("gotoDate", data.starts_at);
    });
    cy.contains(".fc-event", data.move_subject).should("be.visible");
    cy.intercept("POST", "**/api/method/frappe.desk.calendar.update_event").as("move");
    cy.window().its("cur_list.calendar").then(calendar => {
        const [event] = calendar.$cal.fullCalendar("clientEvents", item => item.name === name);
        const proposed = {...event, start: event.start.clone().add(1, "hour"), end: event.end.clone().add(1, "hour")};
        calendar.cal_options.eventDrop(proposed, null, cy.stub().as("revertDrop"));
    });
    cy.wait("@move").its("response.body.booking_error.code").should("eq", "BUSY");
    cy.get("@revertDrop").should("have.been.calledOnce");
    cy.call(calendarContext, {event: name}).its("body.message").should(context => {
        expect(context.booking).to.eq(data.linked_booking);
        expect(context.starts_at).to.eq(data.starts_at);
    });
    cy.call(API + "bookings.get", {booking: data.linked_booking})
        .its("body.message.starts_at").should("eq", data.starts_at);
});

it("AT-10 checks every submitted recipient before booking any position", () => {
    cy.login(data.fixture.editor, data.fixture.password);
    const route = "/app/resource-booking" + (data.project ? "?project=" + encodeURIComponent(data.project) : "");
    visitSearch(route);
    for (const room of data.team_rooms) {
        selectResource(room);
        cy.get('[data-cy="booking-add"]').click();
    }
    if (data.project) {
        cy.get('[data-cy="booking-recipients"]').eq(0).find("option").should(options => {
            const eligible = [...options].map(option => option.value);
            expect(eligible).to.include(data.fixture.portal).and.not.to.include(data.fixture.restricted);
        });
    }
    cy.get('.dn-bundle input[type="email"]').eq(0).type(data.fixture.portal);
    cy.get('.dn-bundle input[type="email"]').eq(1).type(data.fixture.restricted);
    cy.intercept("POST", "**/api/method/" + API + "bookings.create").as("submitTeam");
    cy.get('[data-cy="booking-confirm"]').click();
    cy.wait("@submitTeam").its("response.statusCode").should("eq", 403);
    cy.contains('[role="alert"]', "You do not have access to this operation or location.").should("be.visible");
    cy.get(".dn-bundle").should("be.visible");
});

it("AT-18 records an equipment incident through the booking page", () => {
    cy.login(data.fixture.portal, data.fixture.password);
    visitSearch("/booking");
    selectResource(data.fixture.label);
    cy.contains("button", "Report a problem").click();
    cy.contains("label", "Problem description").find("textarea").type("Synthetic equipment issue");
    cy.intercept("POST", "**/api/method/" + API + "incidents.create").as("incident");
    cy.contains("button", "Send report").click();
    cy.wait("@incident").its("response.body.message.incident").should("be.a", "string").and("not.be.empty");
    cy.contains('[role="status"]', "The problem was recorded.").should("be.visible");
});

it("AT-19 confirms a normal booking without using optional providers", () => {
    cy.login(data.fixture.portal, data.fixture.password);
    visitSearch("/booking");
    selectResource(data.fixture.label);
    cy.get('[data-cy="booking-add"]').click();
    cy.get('[data-cy="booking-confirm"]').click();
    cy.contains('[role="status"]', "The booking is confirmed.").should("be.visible");
    cy.contains(".dn-record", data.fixture.label).should("contain.text", "Confirmed");
});

it("AT-25 shows the confirmed booking after an outbox delivery failure and retry", () => {
    cy.login(data.fixture.portal, data.fixture.password);
    cy.visit("/booking/reservation/" + encodeURIComponent(data.retry_booking));
    cy.get(".dn-record").should("have.attr", "data-booking", data.retry_booking)
        .and("contain.text", data.fixture.label).and("contain.text", "Confirmed");
});

it("Displays meeting notes within an authorized project booking when the provider is installed", () => {
    cy.login(data.fixture.editor, data.fixture.password);
    cy.visit("/app/resource-booking");
    cy.contains(".dn-records h2", "My bookings").should("be.visible");
    if (data.project_booking) {
        cy.get(`[data-booking="${data.project_booking}"]`).within(() => {
            cy.contains("button", "Meeting notes and documents").click();
            cy.contains("a", data.notes).should("have.attr", "href").and("include", "/app/meeting-notes/");
        });
        cy.login(data.fixture.restricted, data.fixture.password);
        cy.call("dinext_booking.integrations.projects.booking_materials", {booking: data.project_booking})
            .its("status").should("eq", 403);
    } else {
        cy.get(`[data-booking="${data.linked_booking}"]`).should("be.visible");
        cy.contains("button", "Meeting notes and documents").should("not.exist");
    }
});
