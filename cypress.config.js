const {execFileSync} = require("node:child_process");
const path = require("node:path");
const os = require("node:os");

module.exports = {
    includeShadowDom: true,
    screenshotOnRunFailure: true,
    screenshotsFolder: process.env.DINEXT_BOOKING_SCREENSHOTS || path.join(os.tmpdir(),"dinext-booking-cypress"),
    video: false,
    viewportWidth: 1280,
    viewportHeight: 850,
    defaultCommandTimeout: 20000,
    pageLoadTimeout: 90000,
    responseTimeout: 45000,
    e2e: {
        specPattern: "cypress/integration/**/*.js",
        setupNodeEvents(on, config) {
            if (!config.env?.desktopSmoke) config.excludeSpecPattern = ["cypress/integration/booking_desktop.js"];
            const site = process.env.FRAPPE_SITE || "localhost";
            const bench = process.env.FRAPPE_BENCH || path.resolve(__dirname,"../..");
            const run = (name, args) => {
                const command = ["--site", site, "execute", name];
                const jsonArgs = args ? JSON.stringify(args) : "";
                // Bench evaluates a Python literal. Preserve quoted JSON strings verbatim.
                if (args) {
                    const pythonValues = {null: "None", true: "True", false: "False"};
                    const literal = jsonArgs.replace(/"(?:[^"\\]|\\.)*"|\b(null|true|false)\b/g,
                        (token, primitive) => pythonValues[primitive] ?? token);
                    command.push("--args", literal);
                }
                let result;
                try {
                    result = execFileSync("bench", command, {encoding: "utf8", timeout: Math.max(90000, config.taskTimeout || 0), cwd: bench});
                } catch (failure) {
                    const credentials = jsonArgs.matchAll(/\\?"(?:password|secret|token)\\?"\s*:\s*\\?"([\w-]+)\\?"/gi);
                    let detail = (failure.stderr || "").trim();
                    for (const [, credential] of credentials) detail = detail.replaceAll(credential, "[redacted]");
                    throw new Error(`Booking fixture ${name} failed (${failure.signal || failure.status}).${detail ? "\n" + detail : ""}`);
                }
                try {
                    return JSON.parse(result.trim().split("\n").at(-1));
                } catch {
                    throw new Error(`Booking fixture ${name} returned an invalid result.`);
                }
            };
            function fixtures(method, args, module = "ui_test_helpers") {
                const url = run("frappe.utils.get_site_url",[site]);
                if (new URL(url).origin !== new URL(config.baseUrl).origin) {
                    throw new Error("Booking browser fixtures must use the configured test site.");
                }
                return run("dinext_booking.tests." + module + "." + method, args);
            }
            on("task", {
                seedBooking: mode => fixtures("seed", [mode ?? 1]),
                cleanupBooking: data => fixtures("cleanup", [data]),
                revokeBookingMembership: data => fixtures("revoke_membership", [data]),
                seedBookingCommands: () => fixtures("seed", undefined, "ui_booking_commands"),
                cleanupBookingCommands: data => fixtures("cleanup", [data], "ui_booking_commands"),
                occupyBookingKit: data => fixtures("occupy", [data.user, data.resource], "ui_booking_commands"),
                findBookingApproval: data => fixtures("task", [data.request, data.reviewer], "ui_booking_commands"),
                seedActiveBooking: () => fixtures("seed", undefined, "extension_test_helpers"),
                cleanupActiveBooking: data => fixtures("cleanup", [data], "extension_test_helpers"),
                seedBookingIntegrations: () => fixtures("seed", undefined, "ui_integration_helpers"),
                cleanupBookingIntegrations: data => fixtures("cleanup", [data], "ui_integration_helpers"),
                seedBookingLifecycle: scenario => fixtures("seed", [scenario], "ui_lifecycle_helpers"),
                cleanupBookingLifecycle: data => fixtures("cleanup", [data], "ui_lifecycle_helpers"),
                offerBookingLifecycleAfterNoShow: data => fixtures("offer_after_no_show", [data], "ui_lifecycle_helpers"),
                countBookingLifecycleArrivals: data => fixtures("count_arrivals", [data], "ui_lifecycle_helpers"),
            });
            return config;
        }
    }
};
