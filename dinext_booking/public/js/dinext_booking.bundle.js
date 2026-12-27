import { createApp } from "vue";
import Booking from "./Booking.vue";
import Operations from "./Operations.vue";
import {loadMessages,useClientMessages,usePortalToken} from "./client";

async function mount(element, mode = "booking", page, isActive = () => true) {
    if (element.dataset.csrf) usePortalToken(element.dataset.csrf);
    const initial = element.dataset.bookingInitial ? JSON.parse(element.dataset.bookingInitial) : undefined;
    if (initial) {
        useClientMessages(initial.messages);
    } else {
        try { await loadMessages(); } catch { /* use the platform dictionary until the session is active */ }
    }
    if (!isActive()) return;
    const app = createApp(mode === "operations" ? Operations : Booking, mode === "booking" ? {initial, page} : {});
    app.mount(element);
    return app;
}

window.dinextBooking = {mount};

function portal() {
    const node = document.getElementById("dinext-booking-portal");
    if (node) mount(node);
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", portal);
else portal();
