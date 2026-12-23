const SHAPES = ".dn-shape[role=button]";
const RENDER_LIMIT = 2000;
const UPDATE_LIMIT = 3000;

function requestTimings(win, since) {
    const trace = [];
    for (const entry of win.performance.getEntriesByType("resource")) {
        if (entry.startTime < since) continue;
        const pathname = new URL(entry.name).pathname;
        if (pathname.includes("/dinext_booking.api.v1.") || pathname.includes("/dinext_booking.bundle.")) {
            trace.push({request: pathname.split("/").at(-1), start_ms: entry.startTime - since,
                        end_ms: entry.responseEnd - since, duration_ms: entry.duration});
        }
    }
    if (since === 0) {
        const [page] = win.performance.getEntriesByType("navigation");
        if (page) trace.unshift({request: "Booking document", start_ms: 0, end_ms: page.responseEnd,
                                duration_ms: page.responseEnd});
    }
    return trace;
}

function observeMap(win, data, state, since) {
    return new Cypress.Promise((resolve) => {
        const finish = (ms, shapes) => resolve({ms, shapes, requests: requestTimings(win, since)});
        const check = () => {
            const map = win.document.querySelector("svg.dn-map");
            const shapes = map?.querySelectorAll(SHAPES);
            const marker = map?.querySelector(`.dn-shape[aria-label^="Load desk ${data.marker} ·"]`);
            const background = map?.querySelector("image")?.getAttribute("href");
            const imageRequest = background && win.performance.getEntriesByName(new URL(background, win.location.href).href)
                .some((entry) => entry.decodedBodySize > 0);
            const visible = map && map.getBoundingClientRect().width > 0 && map.getBoundingClientRect().height > 0;
            if (shapes?.length === data.count && marker?.classList.contains(`dn-${state}`) && visible && imageRequest) {
                // Measure after the browser has had a rendering opportunity with the new map.
                win.requestAnimationFrame(() => finish(win.performance.now() - since, shapes.length));
            } else if (win.performance.now() - since >= 20000) {
                finish(null, shapes?.length || 0);
            } else {
                win.requestAnimationFrame(check);
            }
        };
        win.requestAnimationFrame(check);
    });
}

function changeInterval(button, data) {
    const doc = button.ownerDocument;
    const win = doc.defaultView;
    const marker = doc.querySelector(`svg.dn-map .dn-shape[aria-label^="Load desk ${data.marker} ·"]`);
    expect(marker?.classList.contains("dn-free"), "resource is free in the current interval").to.equal(true);
    for (const field of ["start", "end"]) {
        const input = doc.querySelector(`[data-cy="booking-${field}"]`);
        input.value = data[field];
        input.dispatchEvent(new win.Event("input", {bubbles: true}));
    }
    const painting = observeMap(win, data, "busy", win.performance.now());
    button.click();
    return painting;
}

it("SYS-06 renders 500 shapes and updates the map for a newly selected interval", () => {
    cy.task("loginForLoadMap", null, {log: false}).then((data) => {
        expect(data.count).to.equal(500);
        cy.setCookie("sid", data.sid, {log: false});
        cy.request("/api/method/frappe.auth.get_logged_user").its("body.message").should("eq", data.user);
        let rendered;
        cy.visit("/booking", {onBeforeLoad(win) { rendered = observeMap(win, data, "free", 0); }});
        cy.then({timeout: 22000}, () => rendered).then((initial) => {
            const report = {render: {...initial, limit_ms: RENDER_LIMIT}, update: null};
            cy.task("saveMapMeasurements", report).then(() => {
                expect(initial.shapes, "interactive shapes").to.equal(500);
                expect(initial.ms, "time to see the first complete map").to.be.a("number");
            });

            cy.get('[data-cy="booking-location"]').should("have.value", data.location);
            cy.contains("button", "Find resources").should("be.enabled")
                .then({timeout: 22000}, ($button) => changeInterval($button[0], data))
                .then((update) => {
                    report.update = {...update, limit_ms: UPDATE_LIMIT};
                    cy.task("saveMapMeasurements", report).then(() => {
                        expect(update.shapes, "interactive shapes after changing the interval").to.equal(500);
                        expect(update.ms, "time to show the changed availability").to.be.a("number").and.at.most(UPDATE_LIMIT);
                        expect(initial.ms, "time to see the first complete map").to.be.at.most(RENDER_LIMIT);
                    });
                });
        });
    });
});
