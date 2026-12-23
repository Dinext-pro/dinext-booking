import { createApp } from "vue";
import Booking from "./Booking.vue";
import Operations from "./Operations.vue";
import {loadMessages,useClientMessages,usePortalToken} from "./client";

async function mount(element, mode = "booking") {
    if (element.dataset.mounted) return;
    element.dataset.mounted = "1";
    if (element.dataset.csrf) usePortalToken(element.dataset.csrf);
    const initial = element.dataset.bookingInitial ? JSON.parse(element.dataset.bookingInitial) : undefined;
    if (initial) {
        useClientMessages(initial.messages);
    } else {
        try { await loadMessages(); } catch { /* use the platform dictionary until the session is active */ }
    }
    createApp(mode === "operations" ? Operations : Booking, initial ? {initial} : undefined).mount(element);
}

window.dinextBooking = {mount};

function portal() {
    const node = document.getElementById("dinext-booking-portal");
    if (node) mount(node);
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", portal);
else portal();
