const fs = require("node:fs");
const path = require("node:path");

module.exports = {
    video: false,
    viewportWidth: 1280,
    viewportHeight: 850,
    screenshotsFolder: path.join(process.env.RUNNER_TEMP || "/tmp", "booking-acceptance", "performance-screenshots"),
    e2e: {
        specPattern: "tests/performance/booking_map.cy.js",
        supportFile: false,
        baseUrl: "http://localhost:8000",
        setupNodeEvents(on, config) {
            if (process.env.GITHUB_ACTIONS !== "true" || config.baseUrl !== "http://localhost:8000") {
                throw new Error("Run the map performance check on the disposable CI bench.");
            }
            const fixture = JSON.parse(fs.readFileSync(process.env.DINEXT_BOOKING_LOAD_FIXTURE, "utf8"));
            on("task", {
                async loginForLoadMap() {
                    const {user, password} = fixture.browser;
                    const response = await fetch(`${config.baseUrl}/api/method/login`, {
                        method: "POST",
                        body: new URLSearchParams({usr: user, pwd: password}),
                        redirect: "error",
                    });
                    const cookie = response.headers.getSetCookie().find((value) => value.startsWith("sid="));
                    if (response.status !== 200 || !cookie) throw new Error("Booking map fixture login failed.");
                    return {
                        sid: cookie.split(";", 1)[0].slice(4), user, location: fixture.map_location,
                        marker: fixture.map_marker, count: fixture.dimensions.map_objects,
                        start: fixture.starts_at.slice(0, 16), end: fixture.ends_at.slice(0, 16),
                    };
                },
                saveMapMeasurements(report) {
                    fs.writeFileSync(process.env.DINEXT_BOOKING_MAP_REPORT, JSON.stringify(report, null, 2) + "\n");
                    return null;
                },
            });
            return config;
        },
    },
};
